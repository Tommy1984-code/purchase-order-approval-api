import asyncio
import logging
from typing import Any

from pydantic import ValidationError

from app.core.config import Settings
from app.core.exceptions import (
    AppError,
    NavBusinessError,
    NavResponseError,
    OrderLineNotFoundError,
    OrderNotFoundError,
    UnauthorizedError,
)
from app.schemas.purchase_order import (
    ActionPayload,
    ActionResult,
    ApprovalData,
    ApprovalHistory,
    ItemPurchaseHistory,
    OrderHeader,
    OrderLine,
    PurchaseOrder,
)
from app.services.nav_soap_client import NavClientProtocol, NavCredentials

logger = logging.getLogger("app.approvals")


class ApprovalService:
    def __init__(self, nav_client: NavClientProtocol, settings: Settings) -> None:
        self._nav = nav_client
        self._settings = settings

    async def get_count(self, credentials: NavCredentials) -> int:
        return await self._nav.get_pending_approvals_count(credentials)

    async def get_pending_orders(self, credentials: NavCredentials) -> list[PurchaseOrder]:
        headers = await self._get_headers(credentials)
        if not headers:
            return []

        return await self._gather(
            [self._load_order(credentials, header) for header in headers]
        )

    async def get_order(self, credentials: NavCredentials, order_no: str) -> PurchaseOrder:
        header = await self._find_pending_header(credentials, order_no)
        return await self._load_order(credentials, header)

    async def get_history(
        self, credentials: NavCredentials, order_no: str
    ) -> ApprovalHistory:
        header = await self._find_pending_header(credentials, order_no)
        try:
            payload = await self._nav.get_approval_history(
                credentials, header.order_no
            )
        except AppError as exc:
            raise self._with_order_context(exc, header.order_no) from exc

        try:
            return ApprovalHistory.model_validate(payload)
        except ValidationError as exc:
            raise NavResponseError(
                "Received an invalid approval history",
                details={"order_no": header.order_no},
            ) from exc

    async def get_last_purchase_history(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> ItemPurchaseHistory:
        if line_index < 1:
            raise ValueError("line_index must be greater than zero")
        try:
            payload = await self._nav.get_last_purchase_history(
                credentials, order_no, line_index
            )
        except AppError as exc:
            raise self._with_order_context(exc, order_no) from exc

        error = payload.get("error")
        if error is not None:
            message = str(error).strip() or "Purchase history could not be retrieved"
            lowered = message.casefold()
            if "not authorized" in lowered:
                raise UnauthorizedError(message)
            if "line not found" in lowered:
                raise OrderLineNotFoundError(message)
            if "not pending" in lowered or "not found" in lowered:
                raise OrderNotFoundError(message)
            raise NavBusinessError(message)

        try:
            return ItemPurchaseHistory.model_validate(
                {
                    "order_no": order_no,
                    "line_index": line_index,
                    "previous_purchase": payload.get("previous_purchase"),
                }
            )
        except ValidationError as exc:
            raise NavResponseError(
                "Received an invalid purchase history",
                details={"order_no": order_no, "line_index": line_index},
            ) from exc

    async def approve(self, credentials: NavCredentials, order_no: str) -> ApprovalData:
        header = await self._find_pending_header(credentials, order_no)
        payload = await self._nav.approve_order(credentials, header.order_no)
        result = self._parse_action(payload, "Purchase Order approved")
        return ApprovalData(order_no=header.order_no, result=result)

    async def reject(self, credentials: NavCredentials, order_no: str) -> ApprovalData:
        header = await self._find_pending_header(credentials, order_no)
        payload = await self._nav.reject_order(credentials, header.order_no)
        result = self._parse_action(payload, "Purchase Order rejected")
        return ApprovalData(order_no=header.order_no, result=result)

    async def _get_headers(self, credentials: NavCredentials) -> list[OrderHeader]:
        count = await self._nav.get_pending_approvals_count(credentials)
        if count < 0:
            raise NavResponseError("Received a negative pending order count")
        if count == 0:
            return []

        raw_headers = await self._gather(
            [
                self._nav.get_pending_approval(credentials, index)
                for index in range(1, count + 1)
            ]
        )

        headers: list[OrderHeader] = []
        for index, raw in enumerate(raw_headers, start=1):
            if "error" in raw:
                raise NavResponseError(
                    "Could not retrieve a pending Purchase Order",
                    details={"order_index": index},
                )
            try:
                headers.append(OrderHeader.model_validate(raw))
            except ValidationError as exc:
                raise NavResponseError(
                    "Received an invalid Purchase Order header",
                    details={"order_index": index},
                ) from exc

        if not headers:
            raise NavResponseError("No orders were returned for a non-zero count")
        return headers

    async def _find_pending_header(
        self, credentials: NavCredentials, order_no: str
    ) -> OrderHeader:
        headers = await self._get_headers(credentials)
        header = next(
            (item for item in headers if item.order_no.casefold() == order_no.casefold()),
            None,
        )
        if header is None:
            raise OrderNotFoundError()
        return header

    async def _load_order(
        self, credentials: NavCredentials, header: OrderHeader
    ) -> PurchaseOrder:
        try:
            line_count = await self._nav.get_order_line_count(credentials, header.order_no)
            if line_count < 0:
                raise NavResponseError("Received a negative line count")

            if line_count == 0:
                items: list[OrderLine] = []
            else:
                raw_lines = await self._gather(
                    [
                        self._nav.get_order_line(credentials, header.order_no, index)
                        for index in range(1, line_count + 1)
                    ]
                )
                items = [
                    self._parse_line(raw_line, header.order_no)
                    for raw_line in raw_lines
                ]

            return PurchaseOrder(
                **header.model_dump(exclude={"line_count"}),
                line_count=line_count,
                items=items,
            )
        except AppError as exc:
            raise self._with_order_context(exc, header.order_no) from exc

    @staticmethod
    async def _gather(coroutines: list[Any]) -> list[Any]:
        tasks = [asyncio.create_task(coroutine) for coroutine in coroutines]
        try:
            return await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    @staticmethod
    def _parse_line(raw_line: dict[str, Any], order_no: str) -> OrderLine:
        if "error" in raw_line:
            raise NavResponseError(
                "Could not retrieve a Purchase Order line",
                details={"order_no": order_no},
            )
        try:
            return OrderLine.model_validate(raw_line)
        except ValidationError as exc:
            raise NavResponseError(
                "Received an invalid Purchase Order line",
                details={"order_no": order_no},
            ) from exc

    @staticmethod
    def _parse_action(payload: dict[str, Any], default_message: str) -> ActionResult:
        try:
            action = ActionPayload.model_validate(payload)
        except ValidationError as exc:
            raise NavResponseError("Received an invalid approval response") from exc

        if action.error:
            message = action.error.strip()
            lowered = message.casefold()
            if "not authorized" in lowered:
                raise UnauthorizedError(message)
            if "not found" in lowered:
                raise OrderNotFoundError(message)
            raise NavBusinessError(message)

        if action.success is True:
            return ActionResult(
                success=True,
                message=(action.message or default_message).strip(),
            )

        if action.success is False:
            raise NavBusinessError(
                (action.message or "The approval operation was rejected").strip()
            )

        raise NavResponseError("No approval result was returned")

    @staticmethod
    def _with_order_context(exc: AppError, order_no: str) -> AppError:
        details = dict(exc.details) if isinstance(exc.details, dict) else {}
        details["order_no"] = order_no
        exc.details = details
        if order_no not in exc.message:
            exc.message = f"{exc.message} (Purchase Order {order_no})"
        return exc

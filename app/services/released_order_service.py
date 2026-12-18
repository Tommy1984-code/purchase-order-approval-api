import logging
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from app.core.exceptions import (
    AppError,
    NavBusinessError,
    NavResponseError,
    OrderNotFoundError,
)
from app.schemas.released_order import (
    ReleasedOrder,
    ReleasedOrderHeader,
    ReleasedOrderLine,
    ReleasedOrderSummary,
)
from app.services.async_tasks import gather_or_cancel
from app.services.nav_errors import with_order_context
from app.services.nav_soap_client import NavClientProtocol, NavCredentials

logger = logging.getLogger("app.released_orders")

_NOT_FOUND_MARKERS = ("not found", "not authorized", "not assigned")


def _payload_error(payload: Mapping[str, Any]) -> str | None:
    """Return NAV's ``error`` message when the payload carries one."""
    error = payload.get("error")
    if error is None:
        return None
    message = str(error).strip()
    return message or "The released order request failed"


def _is_not_found(message: str) -> bool:
    lowered = message.casefold()
    return any(marker in lowered for marker in _NOT_FOUND_MARKERS)


class ReleasedOrderService:
    """Released (approved, not yet fully invoiced) Purchase Orders from NAV."""

    def __init__(self, nav_client: NavClientProtocol) -> None:
        self._nav = nav_client

    async def get_count(self, credentials: NavCredentials) -> int:
        count = await self._nav.get_released_orders_count(credentials)
        if count < 0:
            raise NavResponseError("Received a negative released order count")
        return count

    async def get_orders(
        self, credentials: NavCredentials
    ) -> list[ReleasedOrderSummary]:
        count = await self.get_count(credentials)
        if count == 0:
            return []

        raw_summaries = await gather_or_cancel(
            [
                self._nav.get_released_order_summary(credentials, index)
                for index in range(1, count + 1)
            ]
        )

        summaries: list[ReleasedOrderSummary] = []
        for index, raw in enumerate(raw_summaries, start=1):
            error = _payload_error(raw)
            if error is not None:
                if _is_not_found(error):
                    # The order changed between the count and this read. It is
                    # no longer waiting for invoice, so leave it out rather
                    # than failing the whole list for one stale index.
                    logger.info(
                        "released_order_skipped",
                        extra={"order_index": index},
                    )
                    continue
                raise NavResponseError(
                    "Could not retrieve a released Purchase Order",
                    details={"order_index": index},
                )

            try:
                summaries.append(ReleasedOrderSummary.model_validate(raw))
            except ValidationError as exc:
                raise NavResponseError(
                    "Received an invalid released Purchase Order",
                    details={"order_index": index},
                ) from exc
        return summaries

    async def get_order(
        self, credentials: NavCredentials, order_no: str
    ) -> ReleasedOrder:
        try:
            raw_header = await self._nav.get_released_order(credentials, order_no)
        except AppError as exc:
            raise with_order_context(exc, order_no) from exc

        error = _payload_error(raw_header)
        if error is not None:
            if _is_not_found(error):
                raise OrderNotFoundError(
                    "Purchase Order not found or not authorized"
                )
            raise NavBusinessError(error)

        try:
            header = ReleasedOrderHeader.model_validate(raw_header)
        except ValidationError as exc:
            raise NavResponseError(
                "Received an invalid released Purchase Order",
                details={"order_no": order_no},
            ) from exc

        try:
            lines = await self._load_lines(credentials, header)
        except AppError as exc:
            raise with_order_context(exc, header.order_no) from exc

        return ReleasedOrder(**header.model_dump(), lines=lines)

    async def _load_lines(
        self, credentials: NavCredentials, header: ReleasedOrderHeader
    ) -> list[ReleasedOrderLine]:
        if header.lines_total == 0:
            return []

        raw_lines = await gather_or_cancel(
            [
                self._nav.get_released_order_line(
                    credentials, header.order_no, index
                )
                for index in range(1, header.lines_total + 1)
            ]
        )

        lines: list[ReleasedOrderLine] = []
        for index, raw in enumerate(raw_lines, start=1):
            details = {"order_no": header.order_no, "line_no": index}
            error = _payload_error(raw)
            if error is not None:
                if "not found" in error.casefold():
                    raise NavResponseError(
                        f"Purchase Order line {index} was not found",
                        details=details,
                    )
                raise NavResponseError(error, details=details)

            try:
                lines.append(ReleasedOrderLine.model_validate(raw))
            except ValidationError as exc:
                raise NavResponseError(
                    "Received an invalid released Purchase Order line",
                    details=details,
                ) from exc
        return lines

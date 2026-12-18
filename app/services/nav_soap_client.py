import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import anyio
import requests
from pydantic import SecretStr
from requests_ntlm import HttpNtlmAuth

from app.core.config import Settings
from app.core.exceptions import (
    NavAuthenticationError,
    NavAuthorizationError,
    NavResponseError,
    NavSoapError,
    NavTimeoutError,
    NavUnavailableError,
)
from app.utils.json_parser import parse_int, parse_json_object
from app.utils.soap_parser import SoapFault, build_soap_envelope, parse_soap_response

logger = logging.getLogger("app.nav")


@dataclass(frozen=True, slots=True)
class NavCredentials:
    username: str
    password: SecretStr
    domain: str | None = None
    company: str = "asku"

    @property
    def nav_identity(self) -> str:
        if "\\" in self.username or "@" in self.username:
            return self.username
        if self.domain:
            return f"{self.domain}\\{self.username}"
        return self.username

    @property
    def ntlm_username(self) -> str:
        return self.nav_identity

    def __repr__(self) -> str:
        return f"NavCredentials(nav_identity={self.nav_identity!r})"


class NavClientProtocol(Protocol):
    async def get_pending_approvals_count(self, credentials: NavCredentials) -> int: ...

    async def get_pending_approval(
        self, credentials: NavCredentials, order_index: int
    ) -> dict[str, Any]: ...

    async def get_order_line_count(self, credentials: NavCredentials, order_no: str) -> int: ...

    async def get_order_line(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]: ...

    async def get_approval_history(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]: ...

    async def get_last_purchase_history(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]: ...

    async def approve_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]: ...

    async def reject_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]: ...

    async def get_released_orders_count(self, credentials: NavCredentials) -> int: ...

    async def get_released_order_summary(
        self, credentials: NavCredentials, order_index: int
    ) -> dict[str, Any]: ...

    async def get_released_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]: ...

    async def get_released_order_line(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]: ...

    async def end_my_web_sessions(self, credentials: NavCredentials) -> int: ...


class NavSoapClient:
    def __init__(
        self,
        settings: Settings,
        session_factory: Callable[[], requests.Session] | None = None,
        *,
        soap_url: str | None = None,
        soap_namespace: str | None = None,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory or requests.Session
        self._soap_url = soap_url or settings.nav_service_url
        self._soap_namespace = soap_namespace or settings.nav_soap_namespace
        self._semaphore: asyncio.Semaphore | None = None

    @property
    def _limit(self) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._settings.nav_max_concurrency)
        return self._semaphore

    async def get_pending_approvals_count(self, credentials: NavCredentials) -> int:
        result = await self._call(credentials, "GetPendingApprovalsCount", [], retryable=True)
        return parse_int(result)

    async def get_pending_approval(
        self, credentials: NavCredentials, order_index: int
    ) -> dict[str, Any]:
        if order_index < 1:
            raise ValueError("order_index must be greater than zero")
        result = await self._call(
            credentials,
            "GetPendingApprovalsAPI",
            [("orderIndex", order_index)],
            retryable=True,
        )
        return parse_json_object(result)

    async def get_order_line_count(self, credentials: NavCredentials, order_no: str) -> int:
        result = await self._call(
            credentials,
            "GetOrderLineCount",
            [("orderNo", order_no)],
            retryable=True,
        )
        return parse_int(result)

    async def get_order_line(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]:
        if line_index < 1:
            raise ValueError("line_index must be greater than zero")
        result = await self._call(
            credentials,
            "GetOrderLineAPI",
            [("orderNo", order_no), ("lineIndex", line_index)],
            retryable=True,
        )
        return parse_json_object(result)

    async def get_approval_history(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        result = await self._call(
            credentials,
            "GetApprovalHistoryAPI",
            [("orderNo", order_no)],
            retryable=True,
        )
        return parse_json_object(result)

    async def get_last_purchase_history(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]:
        if line_index < 1:
            raise ValueError("line_index must be greater than zero")
        result = await self._call(
            credentials,
            "GetLastPurchaseHistoryAPI",
            [("orderNo", order_no), ("lineIndex", line_index)],
            retryable=True,
        )
        return parse_json_object(result)

    async def approve_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        result = await self._call(
            credentials,
            "ApproveOrder",
            [("orderNo", order_no)],
            retryable=False,
        )
        return parse_json_object(result)

    async def reject_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        result = await self._call(
            credentials,
            "RejectOrder",
            [("orderNo", order_no)],
            retryable=False,
        )
        return parse_json_object(result)

    async def get_released_orders_count(self, credentials: NavCredentials) -> int:
        result = await self._call(
            credentials,
            "GetReleasedOrdersAPI",
            [("orderIndex", 0)],
            retryable=True,
        )
        payload = parse_json_object(result)
        error = payload.get("error")
        if error is not None:
            message = str(error).strip() or "The released order count request failed"
            raise NavResponseError(message)
        count = payload.get("count")
        if isinstance(count, bool) or not isinstance(count, int):
            raise NavResponseError("Received an invalid released order count")
        return count

    async def get_released_order_summary(
        self, credentials: NavCredentials, order_index: int
    ) -> dict[str, Any]:
        if order_index < 1:
            raise ValueError("order_index must be greater than zero")
        result = await self._call(
            credentials,
            "GetReleasedOrdersAPI",
            [("orderIndex", order_index)],
            retryable=True,
        )
        return parse_json_object(result)

    async def get_released_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        result = await self._call(
            credentials,
            "GetReleasedOrderAPI",
            [("orderNo", order_no)],
            retryable=True,
        )
        return parse_json_object(result)

    async def get_released_order_line(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]:
        if line_index < 1:
            raise ValueError("line_index must be greater than zero")
        result = await self._call(
            credentials,
            "GetReleasedOrderLineAPI",
            [("orderNo", order_no), ("lineIndex", line_index)],
            retryable=True,
        )
        return parse_json_object(result)

    async def end_my_web_sessions(self, credentials: NavCredentials) -> int:
        result = await self._call(
            credentials,
            "EndMyWebSessions",
            [],
            retryable=False,
        )
        return parse_int(result)

    async def _call(
        self,
        credentials: NavCredentials,
        operation: str,
        parameters: list[tuple[str, str | int]],
        *,
        retryable: bool,
    ) -> str:
        attempts = self._settings.nav_retry_read_attempts + 1 if retryable else 1

        async with self._limit:
            for attempt in range(1, attempts + 1):
                try:
                    return await anyio.to_thread.run_sync(
                        self._call_once,
                        credentials,
                        operation,
                        parameters,
                    )
                except (NavTimeoutError, NavUnavailableError):
                    if attempt >= attempts:
                        raise
                    logger.warning(
                        "nav_read_retry",
                        extra={
                            "operation": operation,
                            "attempt": attempt,
                            "identity": credentials.nav_identity,
                        },
                    )

        raise NavUnavailableError()

    def _call_once(
        self,
        credentials: NavCredentials,
        operation: str,
        parameters: list[tuple[str, str | int]],
    ) -> str:
        namespace = self._soap_namespace
        envelope = build_soap_envelope(namespace, operation, parameters)
        headers = {
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": f"{namespace}:{operation}",
            "Accept": "text/xml",
        }
        verify: bool | str = self._settings.nav_ca_bundle or self._settings.nav_verify_ssl
        started_at = time.perf_counter()
        session = self._session_factory()

        try:
            response = session.post(
                self._soap_url,
                data=envelope,
                headers=headers,
                auth=HttpNtlmAuth(
                    credentials.ntlm_username,
                    credentials.password.get_secret_value(),
                ),
                timeout=self._settings.nav_timeout,
                verify=verify,
                allow_redirects=False,
            )
        except requests.exceptions.Timeout as exc:
            raise NavTimeoutError() from exc
        except requests.exceptions.SSLError as exc:
            raise NavUnavailableError(
                "Could not establish a secure connection to the upstream service"
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            raise NavUnavailableError() from exc
        except requests.exceptions.RequestException as exc:
            raise NavUnavailableError("The upstream request failed") from exc
        finally:
            session.close()

        duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
        logger.info(
            "nav_call_completed",
            extra={
                "operation": operation,
                "status_code": response.status_code,
                "duration_ms": duration_ms,
                "identity": credentials.nav_identity,
            },
        )

        if response.status_code == 401:
            raise NavAuthenticationError()
        if response.status_code == 403:
            raise NavAuthorizationError()
        if 300 <= response.status_code < 400:
            raise NavSoapError("The upstream endpoint redirected unexpectedly")
        if len(response.content) > self._settings.nav_max_response_bytes:
            raise NavResponseError("The upstream response was too large")

        try:
            result = parse_soap_response(response.content)
        except SoapFault as exc:
            logger.warning(
                "nav_soap_fault",
                extra={
                    "operation": operation,
                    "fault_code": exc.code,
                    "identity": credentials.nav_identity,
                },
            )
            raise NavSoapError() from exc
        except NavResponseError:
            if response.status_code >= 400:
                raise NavSoapError(
                    f"The upstream service returned HTTP {response.status_code}"
                ) from None
            raise

        if response.status_code >= 400:
            raise NavSoapError(
                f"The upstream service returned HTTP {response.status_code}"
            )

        return result


class NavRouter:
    """Dispatches NAV calls to the client of the company in the credentials."""

    def __init__(
        self,
        clients: Mapping[str, NavClientProtocol],
        default_id: str,
    ) -> None:
        if not clients:
            raise ValueError("At least one NAV client must be configured")
        self._clients = dict(clients)
        self._default_id = default_id
        if default_id not in self._clients:
            raise ValueError(f"Default NAV client {default_id!r} is not configured")

    def client_for(self, credentials: NavCredentials) -> NavClientProtocol:
        return self._clients.get(credentials.company) or self._clients[self._default_id]

    async def get_pending_approvals_count(self, credentials: NavCredentials) -> int:
        return await self.client_for(credentials).get_pending_approvals_count(credentials)

    async def get_pending_approval(
        self, credentials: NavCredentials, order_index: int
    ) -> dict[str, Any]:
        return await self.client_for(credentials).get_pending_approval(
            credentials, order_index
        )

    async def get_order_line_count(
        self, credentials: NavCredentials, order_no: str
    ) -> int:
        return await self.client_for(credentials).get_order_line_count(
            credentials, order_no
        )

    async def get_order_line(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]:
        return await self.client_for(credentials).get_order_line(
            credentials, order_no, line_index
        )

    async def get_approval_history(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        return await self.client_for(credentials).get_approval_history(
            credentials, order_no
        )

    async def get_last_purchase_history(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]:
        return await self.client_for(credentials).get_last_purchase_history(
            credentials, order_no, line_index
        )

    async def approve_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        return await self.client_for(credentials).approve_order(credentials, order_no)

    async def reject_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        return await self.client_for(credentials).reject_order(credentials, order_no)

    async def get_released_orders_count(self, credentials: NavCredentials) -> int:
        return await self.client_for(credentials).get_released_orders_count(credentials)

    async def get_released_order_summary(
        self, credentials: NavCredentials, order_index: int
    ) -> dict[str, Any]:
        return await self.client_for(credentials).get_released_order_summary(
            credentials, order_index
        )

    async def get_released_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        return await self.client_for(credentials).get_released_order(
            credentials, order_no
        )

    async def get_released_order_line(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]:
        return await self.client_for(credentials).get_released_order_line(
            credentials, order_no, line_index
        )

    async def end_my_web_sessions(self, credentials: NavCredentials) -> int:
        return await self.client_for(credentials).end_my_web_sessions(credentials)

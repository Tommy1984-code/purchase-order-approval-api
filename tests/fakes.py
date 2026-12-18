from typing import Any

from app.services.nav_soap_client import NavCredentials


class FakeNavClient:
    """In-memory stand-in for the NAV SOAP client.

    Every call is recorded so tests can assert which NAV operations were
    performed, in which order, and with which identity.
    """

    def __init__(self) -> None:
        self.headers: dict[int, dict[str, Any]] = {}
        self.lines: dict[str, list[dict[str, Any]]] = {}
        self.history: dict[str, dict[str, Any]] = {}
        self.purchase_history: dict[tuple[str, int], dict[str, Any]] = {}
        self.released_orders: dict[int, dict[str, Any]] = {}
        self.released_count_override: int | None = None
        self.released_details: dict[str, dict[str, Any]] = {}
        self.released_lines: dict[str, list[dict[str, Any]]] = {}
        self.stopped_sessions: int = 0
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.identities: list[str] = []
        self.passwords: list[str] = []

        self.count_error: Exception | None = None
        self.pending_errors: dict[int, Exception] = {}
        self.line_count_errors: dict[str, Exception] = {}
        self.line_errors: dict[tuple[str, int], Exception] = {}
        self.history_errors: dict[str, Exception] = {}
        self.purchase_history_errors: dict[tuple[str, int], Exception] = {}
        self.approve_error: Exception | None = None
        self.reject_error: Exception | None = None
        self.released_count_error: Exception | None = None
        self.released_summary_errors: dict[int, Exception] = {}
        self.released_detail_errors: dict[str, Exception] = {}
        self.released_line_errors: dict[tuple[str, int], Exception] = {}
        self.end_sessions_error: Exception | None = None

        self.approve_payload: dict[str, Any] = {
            "success": True,
            "message": "Purchase Order approved",
        }
        self.reject_payload: dict[str, Any] = {
            "success": True,
            "message": "Purchase Order rejected",
        }
        self.approved: list[str] = []
        self.rejected: list[str] = []

    def _record(self, operation: str, credentials: NavCredentials, *args: Any) -> None:
        self.calls.append((operation, args))
        self.identities.append(credentials.nav_identity)
        self.passwords.append(credentials.password.get_secret_value())

    async def get_pending_approvals_count(self, credentials: NavCredentials) -> int:
        self._record("get_pending_approvals_count", credentials)
        if self.count_error is not None:
            raise self.count_error
        return len(self.headers)

    async def get_pending_approval(
        self, credentials: NavCredentials, order_index: int
    ) -> dict[str, Any]:
        self._record("get_pending_approval", credentials, order_index)
        error = self.pending_errors.get(order_index)
        if error is not None:
            raise error
        return self.headers[order_index]

    async def get_order_line_count(self, credentials: NavCredentials, order_no: str) -> int:
        self._record("get_order_line_count", credentials, order_no)
        error = self.line_count_errors.get(order_no)
        if error is not None:
            raise error
        return len(self.lines.get(order_no, []))

    async def get_order_line(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]:
        self._record("get_order_line", credentials, order_no, line_index)
        error = self.line_errors.get((order_no, line_index))
        if error is not None:
            raise error
        return self.lines[order_no][line_index - 1]

    async def get_approval_history(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        self._record("get_approval_history", credentials, order_no)
        error = self.history_errors.get(order_no)
        if error is not None:
            raise error
        return self.history[order_no]

    async def get_last_purchase_history(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]:
        self._record("get_last_purchase_history", credentials, order_no, line_index)
        error = self.purchase_history_errors.get((order_no, line_index))
        if error is not None:
            raise error
        return self.purchase_history.get(
            (order_no, line_index), {"previous_purchase": None}
        )

    async def approve_order(self, credentials: NavCredentials, order_no: str) -> dict[str, Any]:
        self._record("approve_order", credentials, order_no)
        if self.approve_error is not None:
            raise self.approve_error
        self.approved.append(order_no)
        return self.approve_payload

    async def reject_order(self, credentials: NavCredentials, order_no: str) -> dict[str, Any]:
        self._record("reject_order", credentials, order_no)
        if self.reject_error is not None:
            raise self.reject_error
        self.rejected.append(order_no)
        return self.reject_payload

    async def get_released_orders_count(self, credentials: NavCredentials) -> int:
        self._record("get_released_orders_count", credentials)
        if self.released_count_error is not None:
            raise self.released_count_error
        if self.released_count_override is not None:
            return self.released_count_override
        return len(self.released_orders)

    async def get_released_order_summary(
        self, credentials: NavCredentials, order_index: int
    ) -> dict[str, Any]:
        self._record("get_released_order_summary", credentials, order_index)
        error = self.released_summary_errors.get(order_index)
        if error is not None:
            raise error
        return self.released_orders[order_index]

    async def get_released_order(
        self, credentials: NavCredentials, order_no: str
    ) -> dict[str, Any]:
        self._record("get_released_order", credentials, order_no)
        error = self.released_detail_errors.get(order_no)
        if error is not None:
            raise error
        return self.released_details[order_no]

    async def get_released_order_line(
        self, credentials: NavCredentials, order_no: str, line_index: int
    ) -> dict[str, Any]:
        self._record("get_released_order_line", credentials, order_no, line_index)
        error = self.released_line_errors.get((order_no, line_index))
        if error is not None:
            raise error
        return self.released_lines[order_no][line_index - 1]

    async def end_my_web_sessions(self, credentials: NavCredentials) -> int:
        self._record("end_my_web_sessions", credentials)
        if self.end_sessions_error is not None:
            raise self.end_sessions_error
        return self.stopped_sessions


def assert_error(response, status_code: int, error_code: str) -> dict[str, Any]:
    assert response.status_code == status_code, response.text
    body = response.json()
    assert body["success"] is False
    assert body["error_code"] == error_code
    assert isinstance(body["message"], str) and body["message"]
    return body


def operations(fake_nav: FakeNavClient) -> list[str]:
    return [name for name, _ in fake_nav.calls]

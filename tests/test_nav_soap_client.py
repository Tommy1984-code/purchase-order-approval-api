import html
import json
import logging
from decimal import Decimal
from typing import Any

import pytest
import requests
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import (
    NavAuthenticationError,
    NavAuthorizationError,
    NavResponseError,
    NavSoapError,
    NavTimeoutError,
    NavUnavailableError,
)
from app.services.nav_soap_client import NavCredentials, NavSoapClient

NAMESPACE = "urn:microsoft-dynamics-schemas/codeunit/PurchaseApprovalAPI"


class FakeResponse:
    def __init__(self, content: bytes, status_code: int = 200) -> None:
        self.content = content
        self.status_code = status_code


class FakeSession:
    def __init__(self, responses: list[FakeResponse | BaseException]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((url, kwargs))
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def close(self) -> None:
        self.closed = True


def envelope(operation: str, return_value: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Body>"
        f'<{operation}_Result xmlns="{NAMESPACE}">'
        f"<return_value>{html.escape(return_value)}</return_value>"
        f"</{operation}_Result>"
        "</soap:Body></soap:Envelope>"
    ).encode()


def fault_envelope(message: str, code: str = "soap:Server") -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap:Body><soap:Fault>"
        f"<faultcode>{code}</faultcode>"
        f"<faultstring>{html.escape(message)}</faultstring>"
        "</soap:Fault></soap:Body></soap:Envelope>"
    ).encode()


def credentials() -> NavCredentials:
    return NavCredentials(
        username="jdoe",
        domain="EXAMPLE",
        password=SecretStr("s3cret-pass"),
    )


def make_client(settings: Settings, session: FakeSession) -> NavSoapClient:
    return NavSoapClient(settings, session_factory=lambda: session)


async def test_count_builds_ntlm_request_without_leaking_password(
    settings: Settings,
) -> None:
    session = FakeSession([FakeResponse(envelope("GetPendingApprovalsCount", "3"))])
    client = make_client(settings, session)

    result = await client.get_pending_approvals_count(credentials())

    assert result == 3
    assert len(session.calls) == 1
    url, request = session.calls[0]
    assert url == "http://nav.test:7047/TEST/WS/Test%20Company/Codeunit/PurchaseApprovalAPI"
    assert request["headers"]["SOAPAction"] == f"{NAMESPACE}:GetPendingApprovalsCount"
    assert request["headers"]["Content-Type"].startswith("text/xml")
    assert request["allow_redirects"] is False
    assert request["timeout"] == (5.0, 30.0)
    assert request["auth"].username == "EXAMPLE\\jdoe"
    assert request["auth"].password == "s3cret-pass"
    assert b"s3cret-pass" not in request["data"]
    assert session.closed is True


@pytest.mark.parametrize(
    ("method", "args", "operation", "expected_parameters"),
    [
        (
            "get_pending_approval",
            (2,),
            "GetPendingApprovalsAPI",
            ["<orderIndex>2</orderIndex>"],
        ),
        (
            "get_order_line_count",
            ("PO-1001",),
            "GetOrderLineCount",
            ["<orderNo>PO-1001</orderNo>"],
        ),
        (
            "get_order_line",
            ("PO-1001", 2),
            "GetOrderLineAPI",
            ["<orderNo>PO-1001</orderNo>", "<lineIndex>2</lineIndex>"],
        ),
        (
            "get_approval_history",
            ("PO-1001",),
            "GetApprovalHistoryAPI",
            ["<orderNo>PO-1001</orderNo>"],
        ),
        (
            "get_last_purchase_history",
            ("PO-1001", 2),
            "GetLastPurchaseHistoryAPI",
            ["<orderNo>PO-1001</orderNo>", "<lineIndex>2</lineIndex>"],
        ),
        (
            "approve_order",
            ("PO-1001",),
            "ApproveOrder",
            ["<orderNo>PO-1001</orderNo>"],
        ),
        (
            "reject_order",
            ("PO-1001",),
            "RejectOrder",
            ["<orderNo>PO-1001</orderNo>"],
        ),
        (
            "get_released_orders_count",
            (),
            "GetReleasedOrdersAPI",
            ["<orderIndex>0</orderIndex>"],
        ),
        (
            "get_released_order_summary",
            (2,),
            "GetReleasedOrdersAPI",
            ["<orderIndex>2</orderIndex>"],
        ),
        (
            "get_released_order",
            ("PO-1001",),
            "GetReleasedOrderAPI",
            ["<orderNo>PO-1001</orderNo>"],
        ),
        (
            "get_released_order_line",
            ("PO-1001", 2),
            "GetReleasedOrderLineAPI",
            ["<orderNo>PO-1001</orderNo>", "<lineIndex>2</lineIndex>"],
        ),
        (
            "end_my_web_sessions",
            (),
            "EndMyWebSessions",
            [],
        ),
    ],
)
async def test_operations_send_wsdl_parameter_names(
    settings: Settings,
    method: str,
    args: tuple[Any, ...],
    operation: str,
    expected_parameters: list[str],
) -> None:
    payload = {"success": True, "message": "ok"}
    numeric = {"get_pending_approvals_count", "get_order_line_count",
               "end_my_web_sessions"}
    if method == "get_released_orders_count":
        return_value = json.dumps({"count": 0})
    else:
        return_value = "0" if method in numeric else json.dumps(payload)
    session = FakeSession([FakeResponse(envelope(operation, return_value))])
    client = make_client(settings, session)

    await getattr(client, method)(credentials(), *args)

    body = session.calls[0][1]["data"].decode()
    assert f"<{operation}" in body
    for parameter in expected_parameters:
        assert parameter in body
    assert session.calls[0][1]["headers"]["SOAPAction"] == f"{NAMESPACE}:{operation}"


async def test_numeric_result_is_parsed(settings: Settings) -> None:
    session = FakeSession([FakeResponse(envelope("GetOrderLineCount", "4"))])
    client = make_client(settings, session)

    assert await client.get_order_line_count(credentials(), "PO-1001") == 4


async def test_invalid_numeric_result_is_rejected(settings: Settings) -> None:
    session = FakeSession([FakeResponse(envelope("GetPendingApprovalsCount", "many"))])
    client = make_client(settings, session)

    with pytest.raises(NavResponseError):
        await client.get_pending_approvals_count(credentials())


async def test_json_result_is_returned(settings: Settings) -> None:
    payload = {
        "item_no": "10000",
        "description": "A4 Paper",
        "quantity": 22,
        "amount_including_vat": 68.82,
    }
    session = FakeSession([FakeResponse(envelope("GetOrderLineAPI", json.dumps(payload)))])
    client = make_client(settings, session)

    result = await client.get_order_line(credentials(), "PO-1001", 1)

    assert result == payload
    assert Decimal(str(result["quantity"])) == Decimal("22")


async def test_invalid_json_result_is_rejected(settings: Settings) -> None:
    session = FakeSession([FakeResponse(envelope("GetPendingApprovalsAPI", "{not json"))])
    client = make_client(settings, session)

    with pytest.raises(NavResponseError):
        await client.get_pending_approval(credentials(), 1)


async def test_json_array_result_is_rejected(settings: Settings) -> None:
    session = FakeSession([FakeResponse(envelope("GetPendingApprovalsAPI", "[]"))])
    client = make_client(settings, session)

    with pytest.raises(NavResponseError):
        await client.get_pending_approval(credentials(), 1)


async def test_soap_fault_becomes_generic_upstream_error(settings: Settings) -> None:
    session = FakeSession(
        [FakeResponse(fault_envelope("Parameter orderNo is null!"), status_code=500)]
    )
    client = make_client(settings, session)

    with pytest.raises(NavSoapError) as exc_info:
        await client.get_order_line_count(credentials(), "PO-1001")

    assert "null" not in exc_info.value.message
    assert exc_info.value.message == "The upstream service returned an error"


async def test_http_error_with_unexpected_body_is_rejected(settings: Settings) -> None:
    session = FakeSession([FakeResponse(b"<html>gateway error</html>", status_code=500)])
    client = make_client(settings, session)

    with pytest.raises(NavSoapError):
        await client.get_pending_approvals_count(credentials())


async def test_http_success_with_error_status_is_rejected(settings: Settings) -> None:
    session = FakeSession(
        [FakeResponse(envelope("GetPendingApprovalsCount", "3"), status_code=500)]
    )
    client = make_client(settings, session)

    with pytest.raises(NavSoapError):
        await client.get_pending_approvals_count(credentials())


async def test_http_401_raises_nav_authentication_error(settings: Settings) -> None:
    session = FakeSession([FakeResponse(b"", status_code=401)])
    client = make_client(settings, session)

    with pytest.raises(NavAuthenticationError):
        await client.get_pending_approvals_count(credentials())


async def test_http_403_raises_nav_authorization_error(settings: Settings) -> None:
    session = FakeSession([FakeResponse(b"", status_code=403)])
    client = make_client(settings, session)

    with pytest.raises(NavAuthorizationError):
        await client.get_pending_approvals_count(credentials())


async def test_redirect_is_rejected(settings: Settings) -> None:
    session = FakeSession([FakeResponse(b"", status_code=302)])
    client = make_client(settings, session)

    with pytest.raises(NavSoapError):
        await client.get_pending_approvals_count(credentials())


async def test_read_timeout_is_retried_once(settings: Settings) -> None:
    session = FakeSession(
        [
            requests.exceptions.Timeout("slow"),
            FakeResponse(envelope("GetPendingApprovalsCount", "2")),
        ]
    )
    client = make_client(settings, session)

    result = await client.get_pending_approvals_count(credentials())

    assert result == 2
    assert len(session.calls) == 2


async def test_read_timeout_exhausts_retries(settings: Settings) -> None:
    session = FakeSession(
        [
            requests.exceptions.Timeout("slow"),
            requests.exceptions.Timeout("still slow"),
        ]
    )
    client = make_client(settings, session)

    with pytest.raises(NavTimeoutError):
        await client.get_pending_approvals_count(credentials())

    assert len(session.calls) == 2


async def test_approve_timeout_is_never_retried(settings: Settings) -> None:
    session = FakeSession([requests.exceptions.Timeout("slow")])
    client = make_client(settings, session)

    with pytest.raises(NavTimeoutError):
        await client.approve_order(credentials(), "PO-1001")

    assert len(session.calls) == 1


async def test_reject_timeout_is_never_retried(settings: Settings) -> None:
    session = FakeSession([requests.exceptions.Timeout("slow")])
    client = make_client(settings, session)

    with pytest.raises(NavTimeoutError):
        await client.reject_order(credentials(), "PO-1001")

    assert len(session.calls) == 1


async def test_connection_failure_is_unavailable(settings: Settings) -> None:
    session = FakeSession(
        [
            requests.exceptions.ConnectionError("down"),
            requests.exceptions.ConnectionError("still down"),
        ]
    )
    client = make_client(settings, session)

    with pytest.raises(NavUnavailableError):
        await client.get_pending_approvals_count(credentials())


async def test_ssl_failure_is_unavailable(settings: Settings) -> None:
    session = FakeSession(
        [
            requests.exceptions.SSLError("bad cert"),
            requests.exceptions.SSLError("bad cert"),
        ]
    )
    client = make_client(settings, session)

    with pytest.raises(NavUnavailableError):
        await client.get_pending_approvals_count(credentials())


async def test_oversized_response_is_rejected(settings: Settings) -> None:
    limited = settings.model_copy(update={"nav_max_response_bytes": 10})
    session = FakeSession([FakeResponse(envelope("GetPendingApprovalsCount", "2"))])
    client = make_client(limited, session)

    with pytest.raises(NavResponseError):
        await client.get_pending_approvals_count(credentials())


async def test_password_is_not_logged(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="app.nav")
    session = FakeSession([FakeResponse(envelope("GetPendingApprovalsCount", "1"))])
    client = make_client(settings, session)

    await client.get_pending_approvals_count(credentials())

    assert "s3cret-pass" not in caplog.text


def test_credentials_repr_hides_password() -> None:
    text = repr(credentials())

    assert "jdoe" in text
    assert "s3cret-pass" not in text


async def test_invalid_indexes_are_rejected_before_any_request(settings: Settings) -> None:
    session = FakeSession([])
    client = make_client(settings, session)

    with pytest.raises(ValueError):
        await client.get_pending_approval(credentials(), 0)
    with pytest.raises(ValueError):
        await client.get_order_line(credentials(), "PO-1001", 0)
    with pytest.raises(ValueError):
        await client.get_last_purchase_history(credentials(), "PO-1001", 0)
    with pytest.raises(ValueError):
        await client.get_released_order_summary(credentials(), 0)
    with pytest.raises(ValueError):
        await client.get_released_order_line(credentials(), "PO-1001", 0)

    assert session.calls == []


async def test_released_order_count_parses_the_json_count(
    settings: Settings,
) -> None:
    session = FakeSession(
        [FakeResponse(envelope("GetReleasedOrdersAPI", json.dumps({"count": 5})))]
    )
    client = make_client(settings, session)

    result = await client.get_released_orders_count(credentials())

    assert result == 5
    body = session.calls[0][1]["data"].decode()
    assert "<orderIndex>0</orderIndex>" in body


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        json.dumps({"error": "Database is busy"}),
        json.dumps({}),
        json.dumps({"count": "5"}),
        json.dumps({"count": True}),
        json.dumps({"count": 5.5}),
    ],
)
async def test_released_order_count_rejects_unexpected_results(
    settings: Settings, payload: str
) -> None:
    session = FakeSession([FakeResponse(envelope("GetReleasedOrdersAPI", payload))])
    client = make_client(settings, session)

    with pytest.raises(NavResponseError):
        await client.get_released_orders_count(credentials())


async def test_released_order_summary_returns_json(settings: Settings) -> None:
    payload = {
        "order_no": "19PO-000392",
        "vendor": "Burayu Factory Fuel (Fantu )",
        "approved_on": "2026-12-15T08:37:19.89Z",
        "total_amount": 112.08,
    }
    session = FakeSession(
        [FakeResponse(envelope("GetReleasedOrdersAPI", json.dumps(payload)))]
    )
    client = make_client(settings, session)

    assert await client.get_released_order_summary(credentials(), 1) == payload


async def test_end_my_web_sessions_parses_the_stopped_count(
    settings: Settings,
) -> None:
    session = FakeSession([FakeResponse(envelope("EndMyWebSessions", "2"))])
    client = make_client(settings, session)

    assert await client.end_my_web_sessions(credentials()) == 2
    request = session.calls[0][1]
    assert request["headers"]["SOAPAction"] == f"{NAMESPACE}:EndMyWebSessions"
    assert b"<EndMyWebSessions" in request["data"]

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import (
    NavSoapError,
    NavTimeoutError,
    NavUnavailableError,
)
from tests.fakes import FakeNavClient, assert_error, operations

APPROVALS_URL = "/api/v1/approvals"


@pytest.fixture
def seeded(
    fake_nav: FakeNavClient,
    sample_orders: dict[int, dict[str, Any]],
    sample_lines: dict[str, list[dict[str, Any]]],
) -> FakeNavClient:
    fake_nav.headers = dict(sample_orders)
    fake_nav.lines = {key: list(value) for key, value in sample_lines.items()}
    return fake_nav


def test_count_returns_integer(client: TestClient, seeded: FakeNavClient, auth_headers) -> None:
    response = client.get(f"{APPROVALS_URL}/count", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["data"] == {"count": 2}


def test_list_returns_all_pending_orders_with_lines(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(APPROVALS_URL, headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    data = body["data"]
    assert body["message"] == "Purchase Orders retrieved successfully"
    assert data["total"] == 2
    assert [order["order_no"] for order in data["orders"]] == ["19PO-000351", "19PO-000350"]

    first, second = data["orders"]
    assert first["vendor"] == "Bantayehu Alamirew"
    assert first["posting_date"] == "2026-12-04"
    assert first["total_amount"] == 68.82
    assert isinstance(first["total_amount"], float)
    assert first["line_count"] == 1
    assert first["items"] == [
        {
            "item_no": "200008",
            "description": "Preform 12.8gm Blue",
            "quantity": 22.0,
            "amount_including_vat": 68.82,
        }
    ]

    assert second["line_count"] == len(second["items"]) == 2
    assert second["items"][1]["item_no"] == "200009"
    assert second["items"][1]["amount_including_vat"] == 40.29


def test_list_returns_empty_payload_when_nothing_is_pending(
    client: TestClient, fake_nav: FakeNavClient, auth_headers
) -> None:
    fake_nav.headers = {}

    response = client.get(APPROVALS_URL, headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["message"] == "No pending Purchase Orders"
    assert response.json()["data"] == {"total": 0, "orders": []}


def test_order_without_lines_returns_empty_items(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.lines["19PO-000351"] = []

    response = client.get(f"{APPROVALS_URL}/19PO-000351", headers=auth_headers)

    assert response.status_code == 200
    order = response.json()["data"]
    assert order["line_count"] == 0
    assert order["items"] == []


def test_get_order_is_case_insensitive_and_returns_canonical_number(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(f"{APPROVALS_URL}/19po-000351", headers=auth_headers)

    assert response.status_code == 200
    order = response.json()["data"]
    assert order["order_no"] == "19PO-000351"
    assert len(order["items"]) == 1


def test_get_order_without_lines_does_not_call_nav_lines(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.lines.pop("19PO-000351")

    response = client.get(f"{APPROVALS_URL}/19PO-000351", headers=auth_headers)

    assert response.status_code == 200
    assert "get_order_line" not in operations(seeded)


def test_get_unknown_order_returns_not_found(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(f"{APPROVALS_URL}/19PO-999999", headers=auth_headers)

    body = assert_error(response, 404, "ORDER_NOT_FOUND")
    assert "not found" in body["message"].casefold()


def test_approve_verifies_pending_status_then_calls_nav(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.post(f"{APPROVALS_URL}/19PO-000351/approve", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Purchase Order approved"
    assert body["data"]["order_no"] == "19PO-000351"
    assert body["data"]["result"] == {
        "success": True,
        "message": "Purchase Order approved",
    }
    assert seeded.approved == ["19PO-000351"]
    assert operations(seeded)[-1] == "approve_order"
    assert operations(seeded).index("get_pending_approval") < operations(seeded).index(
        "approve_order"
    )
    assert set(seeded.identities) == {"ABG\\seare.misgana"}


def test_reject_verifies_pending_status_then_calls_nav(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.post(f"{APPROVALS_URL}/19PO-000350/reject", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["data"]["result"]["message"] == "Purchase Order rejected"
    assert seeded.rejected == ["19PO-000350"]
    assert seeded.approved == []


def test_approving_an_order_that_is_not_pending_never_reaches_nav(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.post(f"{APPROVALS_URL}/19PO-999999/approve", headers=auth_headers)

    assert_error(response, 404, "ORDER_NOT_FOUND")
    assert "approve_order" not in operations(seeded)
    assert seeded.approved == []


def test_approve_uses_the_canonical_order_number(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.post(f"{APPROVALS_URL}/19po-000351/approve", headers=auth_headers)

    assert response.status_code == 200
    assert seeded.approved == ["19PO-000351"]


def test_approve_requires_authentication(client: TestClient, seeded: FakeNavClient) -> None:
    response = client.post(f"{APPROVALS_URL}/19PO-000351/approve")

    assert_error(response, 401, "AUTHENTICATION_REQUIRED")
    assert seeded.approved == []


def test_nav_not_authorized_error_is_forbidden(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.approve_payload = {
        "error": "You are not authorized to reject this order"
    }

    response = client.post(f"{APPROVALS_URL}/19PO-000351/approve", headers=auth_headers)

    body = assert_error(response, 403, "UNAUTHORIZED")
    assert "not authorized" in body["message"].casefold()


def test_nav_business_error_is_conflict(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.reject_payload = {"success": False, "message": "Order already closed"}

    response = client.post(f"{APPROVALS_URL}/19PO-000351/reject", headers=auth_headers)

    body = assert_error(response, 409, "BUSINESS_ERROR")
    assert body["message"] == "Order already closed"


def test_nav_error_string_is_exposed_as_business_error(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.reject_payload = {"error": "Document is not open"}

    response = client.post(f"{APPROVALS_URL}/19PO-000351/reject", headers=auth_headers)

    body = assert_error(response, 409, "BUSINESS_ERROR")
    assert body["message"] == "Document is not open"


def test_nav_missing_result_is_bad_gateway(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.approve_payload = {}

    response = client.post(f"{APPROVALS_URL}/19PO-000351/approve", headers=auth_headers)

    assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")


def test_pending_list_fails_closed_when_one_header_fails(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.pending_errors[2] = NavSoapError()

    response = client.get(APPROVALS_URL, headers=auth_headers)

    body = assert_error(response, 502, "UPSTREAM_ERROR")
    assert "data" not in body


def test_pending_list_fails_closed_when_one_line_fails(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.line_errors[("19PO-000350", 2)] = NavSoapError()

    response = client.get(APPROVALS_URL, headers=auth_headers)

    assert_error(response, 502, "UPSTREAM_ERROR")


def test_nav_line_business_error_is_not_silently_ignored(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.lines["19PO-000351"][0] = {"error": "Item line not found"}

    response = client.get(APPROVALS_URL, headers=auth_headers)

    body = assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")
    assert "line" in body["message"].casefold()


def test_timeout_is_reported_as_gateway_timeout(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.count_error = NavTimeoutError()

    response = client.get(APPROVALS_URL, headers=auth_headers)

    assert_error(response, 504, "UPSTREAM_TIMEOUT")


def test_connection_failure_is_reported_as_unavailable(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.count_error = NavUnavailableError()

    response = client.get(f"{APPROVALS_URL}/count", headers=auth_headers)

    assert_error(response, 503, "SERVICE_UNAVAILABLE")


def test_nav_error_response_uses_only_safe_public_message(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.count_error = NavSoapError()

    response = client.get(f"{APPROVALS_URL}/count", headers=auth_headers)

    body = assert_error(response, 502, "UPSTREAM_ERROR")
    assert body["message"] == "The upstream service returned an error"
    assert body["details"] is None

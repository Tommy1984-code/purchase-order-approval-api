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
    sample_history: dict[str, dict[str, Any]],
    sample_purchase_history: dict[tuple[str, int], dict[str, Any]],
) -> FakeNavClient:
    fake_nav.headers = dict(sample_orders)
    fake_nav.lines = {key: list(value) for key, value in sample_lines.items()}
    fake_nav.history = dict(sample_history)
    fake_nav.purchase_history = dict(sample_purchase_history)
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
    assert [order["order_no"] for order in data["orders"]] == ["PO-1001", "PO-1002"]

    first, second = data["orders"]
    assert first["vendor"] == "Acme Supplies"
    assert first["posting_date"] == "2026-12-04"
    assert first["total_amount"] == 68.82
    assert isinstance(first["total_amount"], float)
    assert first["line_count"] == 1
    assert first["items"] == [
        {
            "item_no": "10000",
            "description": "A4 Paper",
            "quantity": 22.0,
            "unit_of_measure": "PCS",
            "location_code": "10-A-RM-W",
            "current_inventory": 18.0,
            "current_unit_cost": 2.72,
            "previous_unit_cost": 2.55,
            "amount_including_vat": 68.82,
        }
    ]

    assert second["line_count"] == len(second["items"]) == 2
    assert second["items"][1]["item_no"] == "20000"
    assert second["items"][1]["unit_of_measure"] == "BOX"
    assert second["items"][1]["location_code"] == "20-B-SH-1"
    assert second["items"][1]["current_inventory"] == 24.5
    assert second["items"][1]["current_unit_cost"] == 2.65
    assert second["items"][1]["previous_unit_cost"] == 2.6
    assert second["items"][1]["amount_including_vat"] == 40.29


def test_lines_without_inventory_default_to_zero(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    del seeded.lines["PO-1001"][0]["current_inventory"]
    seeded.lines["PO-1002"][0]["current_inventory"] = None
    seeded.lines["PO-1002"][1]["current_inventory"] = "not-a-number"

    response = client.get(APPROVALS_URL, headers=auth_headers)

    assert response.status_code == 200
    orders = response.json()["data"]["orders"]
    assert orders[0]["items"][0]["current_inventory"] == 0.0
    assert orders[1]["items"][0]["current_inventory"] == 0.0
    assert orders[1]["items"][1]["current_inventory"] == 0.0


def test_lines_without_unit_costs_default_to_zero(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    del seeded.lines["PO-1001"][0]["current_unit_cost"]
    seeded.lines["PO-1001"][0]["previous_unit_cost"] = None
    seeded.lines["PO-1002"][0]["current_unit_cost"] = "not-a-number"
    seeded.lines["PO-1002"][1]["previous_unit_cost"] = ""

    response = client.get(APPROVALS_URL, headers=auth_headers)

    assert response.status_code == 200
    orders = response.json()["data"]["orders"]
    assert orders[0]["items"][0]["current_unit_cost"] == 0.0
    assert orders[0]["items"][0]["previous_unit_cost"] == 0.0
    assert orders[1]["items"][0]["current_unit_cost"] == 0.0
    assert orders[1]["items"][1]["previous_unit_cost"] == 0.0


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
    seeded.lines["PO-1001"] = []

    response = client.get(f"{APPROVALS_URL}/PO-1001", headers=auth_headers)

    assert response.status_code == 200
    order = response.json()["data"]
    assert order["line_count"] == 0
    assert order["items"] == []


def test_get_order_is_case_insensitive_and_returns_canonical_number(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(f"{APPROVALS_URL}/po-1001", headers=auth_headers)

    assert response.status_code == 200
    order = response.json()["data"]
    assert order["order_no"] == "PO-1001"
    assert len(order["items"]) == 1


def test_get_order_without_lines_does_not_call_nav_lines(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.lines.pop("PO-1001")

    response = client.get(f"{APPROVALS_URL}/PO-1001", headers=auth_headers)

    assert response.status_code == 200
    assert "get_order_line" not in operations(seeded)


def test_get_unknown_order_returns_not_found(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(f"{APPROVALS_URL}/PO-9999", headers=auth_headers)

    body = assert_error(response, 404, "ORDER_NOT_FOUND")
    assert "not found" in body["message"].casefold()


def test_approve_verifies_pending_status_then_calls_nav(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.post(f"{APPROVALS_URL}/PO-1001/approve", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Purchase Order approved"
    assert body["data"]["order_no"] == "PO-1001"
    assert body["data"]["result"] == {
        "success": True,
        "message": "Purchase Order approved",
    }
    assert seeded.approved == ["PO-1001"]
    assert operations(seeded)[-1] == "approve_order"
    assert operations(seeded).index("get_pending_approval") < operations(seeded).index(
        "approve_order"
    )
    assert set(seeded.identities) == {"EXAMPLE\\jdoe"}


def test_reject_verifies_pending_status_then_calls_nav(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.post(f"{APPROVALS_URL}/PO-1002/reject", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["data"]["result"]["message"] == "Purchase Order rejected"
    assert seeded.rejected == ["PO-1002"]
    assert seeded.approved == []


def test_approving_an_order_that_is_not_pending_never_reaches_nav(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.post(f"{APPROVALS_URL}/PO-9999/approve", headers=auth_headers)

    assert_error(response, 404, "ORDER_NOT_FOUND")
    assert "approve_order" not in operations(seeded)
    assert seeded.approved == []


def test_approve_uses_the_canonical_order_number(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.post(f"{APPROVALS_URL}/po-1001/approve", headers=auth_headers)

    assert response.status_code == 200
    assert seeded.approved == ["PO-1001"]


def test_approve_requires_authentication(client: TestClient, seeded: FakeNavClient) -> None:
    response = client.post(f"{APPROVALS_URL}/PO-1001/approve")

    assert_error(response, 401, "AUTHENTICATION_REQUIRED")
    assert seeded.approved == []


def test_nav_not_authorized_error_is_forbidden(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.approve_payload = {
        "error": "You are not authorized to reject this order"
    }

    response = client.post(f"{APPROVALS_URL}/PO-1001/approve", headers=auth_headers)

    body = assert_error(response, 403, "UNAUTHORIZED")
    assert "not authorized" in body["message"].casefold()


def test_nav_business_error_is_conflict(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.reject_payload = {"success": False, "message": "Order already closed"}

    response = client.post(f"{APPROVALS_URL}/PO-1001/reject", headers=auth_headers)

    body = assert_error(response, 409, "BUSINESS_ERROR")
    assert body["message"] == "Order already closed"


def test_nav_error_string_is_exposed_as_business_error(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.reject_payload = {"error": "Document is not open"}

    response = client.post(f"{APPROVALS_URL}/PO-1001/reject", headers=auth_headers)

    body = assert_error(response, 409, "BUSINESS_ERROR")
    assert body["message"] == "Document is not open"


def test_nav_missing_result_is_bad_gateway(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.approve_payload = {}

    response = client.post(f"{APPROVALS_URL}/PO-1001/approve", headers=auth_headers)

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
    seeded.line_errors[("PO-1002", 2)] = NavSoapError()

    response = client.get(APPROVALS_URL, headers=auth_headers)

    assert_error(response, 502, "UPSTREAM_ERROR")


def test_nav_line_business_error_is_not_silently_ignored(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.lines["PO-1001"][0] = {"error": "Item line not found"}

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


def test_history_returns_the_workflow(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(f"{APPROVALS_URL}/PO-1001/history", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Approval history retrieved"
    assert body["data"] == {
        "order_no": "PO-1001",
        "sender_id": r"EXAMPLE\jdoe",
        "approval_history": [
            {"sequence_no": 1, "approver_id": "supervisor", "status": "Approved"},
            {
                "sequence_no": 2,
                "approver_id": "procurement manager",
                "status": "Open",
            },
        ],
    }
    assert operations(seeded)[-1] == "get_approval_history"


def test_history_grows_with_the_workflow(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.history["PO-1001"]["approval_history"].append(
        {"sequence_no": 3, "approver_id": "finance", "status": "Open"}
    )

    response = client.get(f"{APPROVALS_URL}/PO-1001/history", headers=auth_headers)

    steps = response.json()["data"]["approval_history"]
    assert [step["sequence_no"] for step in steps] == [1, 2, 3]
    assert steps[2]["approver_id"] == "finance"


def test_history_rejects_orders_outside_the_pending_list(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(f"{APPROVALS_URL}/PO-9999/history", headers=auth_headers)

    assert_error(response, 404, "ORDER_NOT_FOUND")


def test_history_invalid_payload_is_reported_as_bad_gateway(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.history["PO-1001"] = {
        "order_no": "PO-1001",
        "approval_history": "not-a-list",
    }

    response = client.get(f"{APPROVALS_URL}/PO-1001/history", headers=auth_headers)

    body = assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")
    assert body["details"] == {"order_no": "PO-1001"}


def test_history_nav_failure_is_reported_as_bad_gateway(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.history_errors["PO-1001"] = NavSoapError()

    response = client.get(f"{APPROVALS_URL}/PO-1001/history", headers=auth_headers)

    body = assert_error(response, 502, "UPSTREAM_ERROR")
    assert "PO-1001" in body["message"]


def test_last_purchase_history_returns_previous_purchase(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(
        f"{APPROVALS_URL}/PO-1001/lines/1/last-purchase", headers=auth_headers
    )

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Last purchase history retrieved"
    assert body["data"] == {
        "order_no": "PO-1001",
        "line_index": 1,
        "previous_purchase": {
            "vendor": "Berbero Petro Chemical plc",
            "item": "A4 Paper",
            "posting_date": "2017-03-03",
            "quantity": 51359.0,
            "total_price": 57290.96,
        },
    }
    assert operations(seeded)[-1] == "get_last_purchase_history"
    assert seeded.calls[-1][1] == ("PO-1001", 1)


def test_last_purchase_history_returns_null_when_none_exists(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(
        f"{APPROVALS_URL}/PO-1002/lines/2/last-purchase", headers=auth_headers
    )

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "No previous purchase history"
    assert body["data"] == {
        "order_no": "PO-1002",
        "line_index": 2,
        "previous_purchase": None,
    }


def test_last_purchase_history_requires_authentication(
    client: TestClient, seeded: FakeNavClient
) -> None:
    response = client.get(f"{APPROVALS_URL}/PO-1001/lines/1/last-purchase")

    assert_error(response, 401, "AUTHENTICATION_REQUIRED")
    assert "get_last_purchase_history" not in operations(seeded)


def test_last_purchase_history_rejects_non_positive_line_index(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    response = client.get(
        f"{APPROVALS_URL}/PO-1001/lines/0/last-purchase", headers=auth_headers
    )

    assert_error(response, 422, "VALIDATION_ERROR")
    assert "get_last_purchase_history" not in operations(seeded)


@pytest.mark.parametrize(
    ("message", "status_code", "error_code"),
    [
        ("You are not authorized to view this order", 403, "UNAUTHORIZED"),
        ("Purchase order not found", 404, "ORDER_NOT_FOUND"),
        ("Purchase order is not pending approval", 404, "ORDER_NOT_FOUND"),
        ("Purchase order line not found", 404, "LINE_NOT_FOUND"),
        ("Could not read purchase history", 409, "BUSINESS_ERROR"),
    ],
)
def test_last_purchase_history_maps_nav_errors(
    client: TestClient,
    seeded: FakeNavClient,
    auth_headers,
    message: str,
    status_code: int,
    error_code: str,
) -> None:
    seeded.purchase_history[("PO-1001", 1)] = {"error": message}

    response = client.get(
        f"{APPROVALS_URL}/PO-1001/lines/1/last-purchase", headers=auth_headers
    )

    body = assert_error(response, status_code, error_code)
    assert body["message"] == message


def test_last_purchase_history_invalid_payload_is_bad_gateway(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.purchase_history[("PO-1001", 1)] = {"previous_purchase": "not-an-object"}

    response = client.get(
        f"{APPROVALS_URL}/PO-1001/lines/1/last-purchase", headers=auth_headers
    )

    body = assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")
    assert body["details"] == {"order_no": "PO-1001", "line_index": 1}


def test_last_purchase_history_invalid_date_is_bad_gateway(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.purchase_history[("PO-1001", 1)] = {
        "previous_purchase": {"vendor": "Acme", "posting_date": "not-a-date"}
    }

    response = client.get(
        f"{APPROVALS_URL}/PO-1001/lines/1/last-purchase", headers=auth_headers
    )

    assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")


def test_last_purchase_history_nav_failure_is_bad_gateway(
    client: TestClient, seeded: FakeNavClient, auth_headers
) -> None:
    seeded.purchase_history_errors[("PO-1001", 1)] = NavSoapError()

    response = client.get(
        f"{APPROVALS_URL}/PO-1001/lines/1/last-purchase", headers=auth_headers
    )

    body = assert_error(response, 502, "UPSTREAM_ERROR")
    assert "PO-1001" in body["message"]

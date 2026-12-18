from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import NavSoapError, NavTimeoutError, NavUnavailableError
from tests.fakes import FakeNavClient, assert_error, operations

RELEASED_URL = "/api/v1/released-orders"


def _line(
    line_no: int,
    *,
    quantity: float = 22,
    received: float = 0,
    invoiced: float = 0,
    unit_cost: float = 4.43,
    amount: float = 112.08,
) -> dict[str, Any]:
    return {
        "line_no": line_no,
        "type": "Item",
        "item_no": "200007",
        "description": "Preform 20.8gm Blue",
        "unit_of_measure": "PCS",
        "location_code": "10-A-RM-W",
        "quantity": quantity,
        "quantity_received": received,
        "quantity_invoiced": invoiced,
        "unit_cost": unit_cost,
        "amount_including_vat": amount,
    }


def _header(order_no: str = "19PO-000392", **overrides: Any) -> dict[str, Any]:
    header: dict[str, Any] = {
        "order_no": order_no,
        "vendor": "Burayu Factory Fuel (Fantu )",
        "posting_date": "2026-12-15",
        "status": "Released",
        "approved_on": "2026-12-15T08:37:19.89Z",
        "total_amount": 112.08,
        "lines_total": 1,
        "approvals": [
            {
                "sequence": 1,
                "approver": "supervisour",
                "status": "Approved",
                "approved_on": "2026-12-15T08:31:40.81Z",
            },
            {
                "sequence": 2,
                "approver": "manger",
                "status": "Approved",
                "approved_on": "2026-12-15T08:33:50.657Z",
            },
            {
                "sequence": 3,
                "approver": "ceo",
                "status": "Approved",
                "approved_on": "2026-12-15T08:37:19.89Z",
            },
        ],
    }
    header.update(overrides)
    return header


@pytest.fixture
def seeded(fake_nav: FakeNavClient) -> FakeNavClient:
    fake_nav.released_orders = {
        1: {
            "order_no": "19PO-000392",
            "vendor": "Burayu Factory Fuel (Fantu )",
            "approved_on": "2026-12-15T08:37:19.89Z",
            "total_amount": 112.08,
        },
        2: {
            "order_no": "19PO-000387",
            "vendor": "ABC Trading",
            "approved_on": "2026-12-14T13:05:00.5Z",
            "total_amount": 15400.0,
        },
    }
    fake_nav.released_details = {
        "19PO-000392": _header(lines_total=3),
        "19PO-000387": _header(
            "19PO-000387",
            vendor="ABC Trading",
            total_amount=15400.0,
            lines_total=0,
        ),
    }
    fake_nav.released_lines = {
        "19PO-000392": [
            _line(1, quantity=22, received=0, invoiced=0),
            _line(2, quantity=10, received=8, invoiced=5, amount=50.0),
            _line(3, quantity=4, received=4, invoiced=4, amount=9.5),
        ]
    }
    return fake_nav


def test_count_returns_the_nav_released_order_count(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    response = client.get(f"{RELEASED_URL}/count", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Released order count retrieved"
    assert body["data"] == {"count": 2}
    assert operations(seeded)[-1] == "get_released_orders_count"


def test_list_returns_released_order_summaries(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    response = client.get(RELEASED_URL, headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Released Purchase Orders retrieved successfully"
    data = body["data"]
    assert data["total"] == 2
    assert data["orders"] == [
        {
            "order_no": "19PO-000392",
            "vendor": "Burayu Factory Fuel (Fantu )",
            "approved_on": "2026-12-15T08:37:19.890000Z",
            "total_amount": 112.08,
        },
        {
            "order_no": "19PO-000387",
            "vendor": "ABC Trading",
            "approved_on": "2026-12-14T13:05:00.500000Z",
            "total_amount": 15400.0,
        },
    ]

    released_calls = [
        (name, args)
        for name, args in seeded.calls
        if name
        in {
            "get_released_orders_count",
            "get_released_order_summary",
        }
    ]
    assert released_calls == [
        ("get_released_orders_count", ()),
        ("get_released_order_summary", (1,)),
        ("get_released_order_summary", (2,)),
    ]


def test_list_returns_empty_when_no_orders_are_released(
    client: TestClient, fake_nav: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    response = client.get(RELEASED_URL, headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "No released Purchase Orders"
    assert body["data"] == {"total": 0, "orders": []}
    assert "get_released_order_summary" not in operations(fake_nav)


def test_list_skips_an_order_that_changed_between_count_and_fetch(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    seeded.released_orders[2] = {
        "error": "Order not found or not authorized"
    }

    response = client.get(RELEASED_URL, headers=auth_headers)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1
    assert [order["order_no"] for order in data["orders"]] == ["19PO-000392"]


def test_list_fails_when_a_summary_has_another_error(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    seeded.released_orders[2] = {"error": "Database is busy"}

    response = client.get(RELEASED_URL, headers=auth_headers)

    assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")


def test_list_fails_on_an_invalid_summary(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    del seeded.released_orders[1]["order_no"]

    response = client.get(RELEASED_URL, headers=auth_headers)

    assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")


def test_list_rejects_a_negative_count(
    client: TestClient, fake_nav: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    fake_nav.released_count_override = -1

    response = client.get(RELEASED_URL, headers=auth_headers)

    assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")


def test_detail_returns_the_header_approvals_and_computed_lines(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    response = client.get(f"{RELEASED_URL}/19PO-000392", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "Released Purchase Order retrieved successfully"
    order = body["data"]

    assert order["order_no"] == "19PO-000392"
    assert order["vendor"] == "Burayu Factory Fuel (Fantu )"
    assert order["posting_date"] == "2026-12-15"
    assert order["status"] == "Released"
    assert order["approved_on"] == "2026-12-15T08:37:19.890000Z"
    assert order["total_amount"] == 112.08
    assert isinstance(order["total_amount"], float)
    assert order["lines_total"] == 3
    assert "approved_by" not in order
    assert order["approvals"] == [
        {
            "sequence": 1,
            "approver": "supervisour",
            "status": "Approved",
            "approved_on": "2026-12-15T08:31:40.810000Z",
        },
        {
            "sequence": 2,
            "approver": "manger",
            "status": "Approved",
            "approved_on": "2026-12-15T08:33:50.657000Z",
        },
        {
            "sequence": 3,
            "approver": "ceo",
            "status": "Approved",
            "approved_on": "2026-12-15T08:37:19.890000Z",
        },
    ]

    first, second, third = order["lines"]
    assert first == {
        "line_no": 1,
        "type": "Item",
        "item_no": "200007",
        "description": "Preform 20.8gm Blue",
        "unit_of_measure": "PCS",
        "location_code": "10-A-RM-W",
        "quantity": 22.0,
        "quantity_received": 0.0,
        "quantity_invoiced": 0.0,
        "quantity_remaining": 22.0,
        "unit_cost": 4.43,
        "amount_including_vat": 112.08,
        "invoice_status": "not_invoiced",
    }
    assert second["quantity_remaining"] == 5.0
    assert second["invoice_status"] == "partially_invoiced"
    assert third["quantity_remaining"] == 0.0
    assert third["invoice_status"] == "fully_invoiced"


def test_detail_without_lines_does_not_call_nav_lines(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    response = client.get(f"{RELEASED_URL}/19PO-000387", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["data"]["lines"] == []
    assert "get_released_order_line" not in operations(seeded)


def test_detail_line_defaults_are_tolerant(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    seeded.released_details["19PO-000392"]["lines_total"] = 1
    seeded.released_lines["19PO-000392"] = [
        {
            "line_no": 1,
            "item_no": "200007",
            "description": "Preform 20.8gm Blue",
            "quantity": 5,
            "quantity_received": "",
            "quantity_invoiced": "not-a-number",
            "unit_cost": None,
            "amount_including_vat": 12.5,
        }
    ]

    response = client.get(f"{RELEASED_URL}/19PO-000392", headers=auth_headers)

    assert response.status_code == 200
    line = response.json()["data"]["lines"][0]
    assert line["type"] == "Item"
    assert line["unit_of_measure"] == ""
    assert line["location_code"] == ""
    assert line["quantity_received"] == 0.0
    assert line["quantity_invoiced"] == 0.0
    assert line["quantity_remaining"] == 5.0
    assert line["unit_cost"] == 0.0
    assert line["invoice_status"] == "not_invoiced"


def test_detail_returns_not_found_for_an_unknown_or_unauthorized_order(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    seeded.released_details["19PO-000399"] = {
        "error": "Order not found or not authorized"
    }

    response = client.get(f"{RELEASED_URL}/19PO-000399", headers=auth_headers)

    body = assert_error(response, 404, "ORDER_NOT_FOUND")
    assert body["message"] == "Purchase Order not found or not authorized"


def test_detail_maps_other_nav_errors_to_a_business_error(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    seeded.released_details["19PO-000392"] = {
        "error": "Purchase Order is not released"
    }

    response = client.get(f"{RELEASED_URL}/19PO-000392", headers=auth_headers)

    body = assert_error(response, 409, "BUSINESS_ERROR")
    assert body["message"] == "Purchase Order is not released"


def test_detail_reports_a_missing_line_as_an_upstream_error(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    seeded.released_lines["19PO-000392"][1] = {"error": "Line not found"}

    response = client.get(f"{RELEASED_URL}/19PO-000392", headers=auth_headers)

    body = assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")
    assert "line 2" in body["message"]
    assert body["details"]["order_no"] == "19PO-000392"
    assert body["details"]["line_no"] == 2


def test_detail_rejects_an_invalid_line(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    del seeded.released_lines["19PO-000392"][0]["description"]

    response = client.get(f"{RELEASED_URL}/19PO-000392", headers=auth_headers)

    assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")


def test_detail_rejects_a_naive_approved_timestamp(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    seeded.released_details["19PO-000392"]["approved_on"] = "2026-12-15T08:37:19"

    response = client.get(f"{RELEASED_URL}/19PO-000392", headers=auth_headers)

    assert_error(response, 502, "INVALID_UPSTREAM_RESPONSE")


def test_detail_accepts_an_approval_without_a_timestamp(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    seeded.released_details["19PO-000392"]["approvals"] = [
        {
            "sequence": 1,
            "approver": "supervisour",
            "status": "Approved",
            "approved_on": "",
        }
    ]

    response = client.get(f"{RELEASED_URL}/19PO-000392", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["data"]["approvals"] == [
        {
            "sequence": 1,
            "approver": "supervisour",
            "status": "Approved",
            "approved_on": None,
        }
    ]


def test_detail_adds_the_order_number_to_nav_failures(
    client: TestClient, seeded: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    seeded.released_detail_errors["19PO-000392"] = NavUnavailableError()

    response = client.get(f"{RELEASED_URL}/19PO-000392", headers=auth_headers)

    body = assert_error(response, 503, "SERVICE_UNAVAILABLE")
    assert "19PO-000392" in body["message"]
    assert body["details"] == {"order_no": "19PO-000392"}


def test_released_count_timeout_is_gateway_timeout(
    client: TestClient, fake_nav: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    fake_nav.released_count_error = NavTimeoutError()

    response = client.get(f"{RELEASED_URL}/count", headers=auth_headers)

    assert_error(response, 504, "UPSTREAM_TIMEOUT")


def test_released_soap_error_is_bad_gateway(
    client: TestClient, fake_nav: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    fake_nav.released_count_error = NavSoapError()

    response = client.get(f"{RELEASED_URL}/count", headers=auth_headers)

    assert_error(response, 502, "UPSTREAM_ERROR")


def test_released_endpoints_require_authentication(client: TestClient) -> None:
    for path in (RELEASED_URL, f"{RELEASED_URL}/count", f"{RELEASED_URL}/19PO-000392"):
        response = client.get(path)
        assert_error(response, 401, "AUTHENTICATION_REQUIRED")


def test_unsafe_released_order_number_is_rejected(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.get(f"{RELEASED_URL}/19PO%20DROP", headers=auth_headers)

    assert_error(response, 422, "VALIDATION_ERROR")

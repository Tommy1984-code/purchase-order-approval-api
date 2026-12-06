from fastapi.testclient import TestClient

from tests.fakes import FakeNavClient


def test_health_is_public(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["data"] == {"status": "ok", "version": "1.0.0"}
    assert response.headers["X-Request-ID"]


def test_safe_request_id_is_echoed(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-ID": "abc-123.test"})

    assert response.headers["X-Request-ID"] == "abc-123.test"


def test_unsafe_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-ID": "bad id <script>"})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] != "bad id <script>"
    assert len(response.headers["X-Request-ID"]) == 32


def test_connection_health_returns_caller_identity(
    client: TestClient,
    fake_nav: FakeNavClient,
    auth_headers: dict[str, str],
) -> None:
    fake_nav.headers = {
        1: {
            "order_no": "19PO-000351",
            "vendor": "Bantayehu Alamirew",
            "posting_date": "2026-12-04",
            "total_amount": 68.82,
            "line_count": 1,
        }
    }

    response = client.get("/api/v1/health/connection", headers=auth_headers)

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["connected"] is True
    assert body["pending_count"] == 1
    assert body["identity"] == "ABG\\seare.misgana"


def test_unknown_route_returns_json_error(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error_code"] == "NOT_FOUND"


def test_wrong_method_returns_json_error(client: TestClient) -> None:
    response = client.request("DELETE", "/api/v1/approvals")

    assert response.status_code == 405
    assert response.json()["error_code"] == "METHOD_NOT_ALLOWED"


def test_openapi_has_clear_title_and_summary(client: TestClient) -> None:
    info = client.get("/openapi.json").json()["info"]

    assert info["title"] == "Purchase Approval API"
    assert info["summary"] == "Purchase Order approval and rejection API"
    assert info["description"].startswith(
        "REST API for retrieving pending Purchase Orders"
    )
    assert "NAV" not in info["description"]
    assert "Flutter" not in info["description"]
    assert "NAV" not in info["summary"]
    assert "Flutter" not in info["summary"]


def test_openapi_has_no_product_specific_wording(client: TestClient) -> None:
    document = client.get("/openapi.json").text

    assert "NAV" not in document
    assert "Flutter" not in document

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.fakes import FakeNavClient

NGROK_HOST = "cecilia-hawklike-barbarically.ngrok-free.dev"
DOCS_PATHS = ["/docs", "/redoc", "/openapi.json"]


@pytest.mark.parametrize("path", DOCS_PATHS)
@pytest.mark.parametrize(
    "host",
    ["localhost:8010", "127.0.0.1:8010", "[::1]:8010"],
)
def test_docs_are_served_on_local_hosts(
    client: TestClient, path: str, host: str
) -> None:
    response = client.get(path, headers={"Host": host})

    assert response.status_code == 200


@pytest.mark.parametrize("path", DOCS_PATHS)
def test_docs_are_hidden_when_request_carries_tunnel_host(
    client: TestClient, path: str
) -> None:
    response = client.get(path, headers={"Host": NGROK_HOST})

    assert response.status_code == 404
    assert response.json() == {
        "success": False,
        "message": "Resource not found",
        "error_code": "NOT_FOUND",
        "details": None,
    }


@pytest.mark.parametrize("path", DOCS_PATHS)
def test_docs_are_hidden_when_forwarded_host_is_remote(
    client: TestClient, path: str
) -> None:
    response = client.get(path, headers={"X-Forwarded-Host": NGROK_HOST})

    assert response.status_code == 404
    assert response.json()["error_code"] == "NOT_FOUND"


@pytest.mark.parametrize("path", DOCS_PATHS)
def test_docs_are_hidden_when_forwarded_for_is_remote(
    client: TestClient, path: str
) -> None:
    response = client.get(path, headers={"X-Forwarded-For": "196.191.186.84"})

    assert response.status_code == 404
    assert response.json()["error_code"] == "NOT_FOUND"


def test_docs_gate_does_not_block_other_routes(client: TestClient) -> None:
    response = client.get(
        "/api/v1/health",
        headers={"Host": NGROK_HOST, "X-Forwarded-Host": NGROK_HOST},
    )

    assert response.status_code == 200
    assert response.json()["data"]["status"] == "ok"


def test_docs_can_be_made_public_explicitly(
    settings: Settings, fake_nav: FakeNavClient
) -> None:
    app = create_app(
        settings=settings.model_copy(update={"docs_local_only": False}),
        nav_client=fake_nav,
    )

    with TestClient(app, base_url=f"http://{NGROK_HOST}") as remote_client:
        assert remote_client.get("/docs").status_code == 200
        assert remote_client.get("/openapi.json").status_code == 200


def test_docs_are_absent_when_disabled(
    settings: Settings, fake_nav: FakeNavClient
) -> None:
    app = create_app(
        settings=settings.model_copy(update={"docs_enabled": False}),
        nav_client=fake_nav,
    )

    with TestClient(app, base_url="http://localhost") as local_client:
        for path in DOCS_PATHS:
            assert local_client.get(path).status_code == 404

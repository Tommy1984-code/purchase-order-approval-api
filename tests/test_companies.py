from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.companies import CompanyRegistry
from app.core.config import CompanyConfig, Settings
from app.main import create_app
from app.services.nav_soap_client import NavCredentials, NavRouter
from tests.fakes import FakeNavClient, assert_error

COMPANIES_URL = "/api/v1/companies"
LOGIN_URL = "/api/v1/auth/login"
GIRUM_TITLE = "Girum Hospital"
GIRUM_URL = (
    "http://girum.test:4445/GIRUM/WS/Girum%20Hospital/Codeunit/PurchaseApprovalAPI"
)


def _settings_with_companies(base: Settings) -> Settings:
    return Settings(
        _env_file=None,
        nav_base_url=base.nav_base_url,
        nav_instance=base.nav_instance,
        nav_company=base.nav_company,
        auth_default_domain=base.auth_default_domain,
        session_encryption_key=base.session_encryption_key,
        log_level="WARNING",
        login_rate_limit_attempts=base.login_rate_limit_attempts,
        login_rate_limit_window_seconds=base.login_rate_limit_window_seconds,
        extra_companies=[
            CompanyConfig(id="girum", title=GIRUM_TITLE, nav_url=GIRUM_URL)
        ],
    )


@pytest.fixture
def company_clients() -> tuple[FakeNavClient, FakeNavClient]:
    return FakeNavClient(), FakeNavClient()


@pytest.fixture
def multi_client(
    settings: Settings, company_clients: tuple[FakeNavClient, FakeNavClient]
) -> TestClient:
    asku, girum = company_clients
    router = NavRouter({"asku": asku, "girum": girum}, default_id="asku")
    app = create_app(settings=_settings_with_companies(settings), nav_client=router)
    return TestClient(app)


def _login(
    client: TestClient,
    company: str | None = None,
    **overrides: Any,
) -> Any:
    payload: dict[str, Any] = {
        "domain": "EXAMPLE",
        "username": "jdoe",
        "password": "correct-horse-battery-staple",
    }
    payload.update(overrides)
    headers = {"X-Company": company} if company else {}
    return client.post(LOGIN_URL, json=payload, headers=headers)


def test_companies_endpoint_lists_the_default_company(client: TestClient) -> None:
    response = client.get(COMPANIES_URL)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["companies"] == [{"id": "asku", "title": "ASKU"}]


def test_companies_endpoint_lists_every_configured_company(
    multi_client: TestClient,
) -> None:
    data = multi_client.get(COMPANIES_URL).json()["data"]

    assert [(item["id"], item["title"]) for item in data["companies"]] == [
        ("asku", "ASKU"),
        ("girum", GIRUM_TITLE),
    ]


def test_login_defaults_to_the_default_company(
    client: TestClient, fake_nav: FakeNavClient
) -> None:
    response = _login(client)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["company"] == "ASKU"
    assert data["company_id"] == "asku"
    credentials = client.app.state.session_manager.resolve(data["access_token"])
    assert credentials.company == "asku"


def test_login_routes_to_the_selected_company(
    multi_client: TestClient, company_clients: tuple[FakeNavClient, FakeNavClient]
) -> None:
    asku, girum = company_clients

    response = _login(multi_client, company=GIRUM_TITLE)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["company"] == GIRUM_TITLE
    assert data["company_id"] == "girum"
    assert [call[0] for call in girum.calls] == ["get_pending_approvals_count"]
    assert asku.calls == []


def test_company_header_is_case_insensitive(
    multi_client: TestClient, company_clients: tuple[FakeNavClient, FakeNavClient]
) -> None:
    asku, girum = company_clients

    response = _login(multi_client, company="  girum HOSPITAL ")

    assert response.status_code == 200
    assert response.json()["data"]["company_id"] == "girum"
    assert girum.calls and not asku.calls


def test_company_id_is_accepted_as_a_header_value(
    multi_client: TestClient, company_clients: tuple[FakeNavClient, FakeNavClient]
) -> None:
    asku, girum = company_clients

    response = _login(multi_client, company="girum")

    assert response.status_code == 200
    assert girum.calls and not asku.calls


def test_login_with_unknown_company_is_rejected(multi_client: TestClient) -> None:
    response = _login(multi_client, company="ACME")

    assert_error(response, 400, "UNKNOWN_COMPANY")


def test_mismatched_company_header_is_rejected(multi_client: TestClient) -> None:
    login = _login(multi_client)
    token = login.json()["data"]["access_token"]

    response = multi_client.get(
        "/api/v1/approvals/count",
        headers={
            "Authorization": f"Bearer {token}",
            "X-Company": GIRUM_TITLE,
        },
    )

    assert_error(response, 400, "COMPANY_MISMATCH")


def test_matching_company_header_is_accepted(multi_client: TestClient) -> None:
    token = _login(multi_client).json()["data"]["access_token"]

    response = multi_client.get(
        "/api/v1/approvals/count",
        headers={"Authorization": f"Bearer {token}", "X-Company": "asku"},
    )

    assert response.status_code == 200


def test_session_company_is_used_when_the_header_is_missing(
    multi_client: TestClient, company_clients: tuple[FakeNavClient, FakeNavClient]
) -> None:
    asku, girum = company_clients
    token = _login(multi_client, company=GIRUM_TITLE).json()["data"]["access_token"]

    response = multi_client.get(
        "/api/v1/approvals/count",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["count"] == 0
    assert [call[0] for call in girum.calls].count("get_pending_approvals_count") == 2
    assert asku.calls == []


def test_registry_resolves_titles_and_ids(settings: Settings) -> None:
    registry = CompanyRegistry.from_settings(_settings_with_companies(settings))

    assert registry.default.title == "ASKU"
    assert registry.resolve(None).id == "asku"
    assert registry.resolve("girum").id == "girum"
    assert registry.resolve("  Girum   Hospital ").id == "girum"
    assert registry.get("GIRUM").title == GIRUM_TITLE
    assert registry.find("nope") is None


def test_extra_companies_cannot_duplicate_titles(settings: Settings) -> None:
    with pytest.raises(ValueError):
        Settings(
            _env_file=None,
            nav_base_url=settings.nav_base_url,
            nav_instance=settings.nav_instance,
            nav_company=settings.nav_company,
            session_encryption_key=settings.session_encryption_key,
            extra_companies=[
                CompanyConfig(id="girum", title="Girum Hospital", nav_url=GIRUM_URL),
                CompanyConfig(
                    id="other",
                    title="girum hospital",
                    nav_url=GIRUM_URL,
                ),
            ],
        )


def test_nav_router_falls_back_to_the_default_client() -> None:
    asku = FakeNavClient()
    router = NavRouter({"asku": asku}, default_id="asku")
    credentials = NavCredentials(
        username="jdoe",
        password=SecretStr("secret"),
        company="missing",
    )

    assert router.client_for(credentials) is asku

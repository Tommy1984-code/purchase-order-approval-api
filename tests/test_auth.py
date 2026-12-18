import hashlib

from fastapi.testclient import TestClient

from app.core.exceptions import NavAuthenticationError, NavAuthorizationError, NavSoapError
from tests.fakes import FakeNavClient, assert_error, operations

LOGIN_URL = "/api/v1/auth/login"
VALID_PASSWORD = "correct-horse-battery-staple"


def login(client: TestClient, **overrides):
    payload = {
        "domain": "EXAMPLE",
        "username": "jdoe",
        "password": VALID_PASSWORD,
    }
    payload.update(overrides)
    return client.post(LOGIN_URL, json=payload)


def test_login_returns_bearer_token_and_identity(
    client: TestClient, fake_nav: FakeNavClient
) -> None:
    response = login(client)

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    data = body["data"]
    assert data["token_type"] == "bearer"
    assert data["expires_in"] == 900
    assert data["identity"] == "EXAMPLE\\jdoe"
    assert len(data["access_token"]) >= 43
    assert VALID_PASSWORD not in response.text
    assert fake_nav.identities == ["EXAMPLE\\jdoe"]
    assert fake_nav.passwords == [VALID_PASSWORD]


def test_token_is_stored_only_as_a_hash(client: TestClient) -> None:
    token = login(client).json()["data"]["access_token"]
    manager = client.app.state.session_manager

    assert token not in manager._sessions
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert token_hash in manager._sessions
    assert manager._sessions[token_hash].encrypted_password != token


def test_login_accepts_domain_qualified_username(client: TestClient) -> None:
    response = login(client, domain=None, username="EXAMPLE\\jdoe")

    assert response.status_code == 200
    assert response.json()["data"]["identity"] == "EXAMPLE\\jdoe"


def test_login_accepts_upn_username(client: TestClient) -> None:
    response = login(client, domain=None, username="user@example.com")

    assert response.status_code == 200
    assert response.json()["data"]["identity"] == "user@example.com"


def test_login_applies_the_default_domain_to_a_bare_username(
    client: TestClient, fake_nav: FakeNavClient
) -> None:
    response = login(client, domain=None, username="jdoe")

    assert response.status_code == 200
    assert response.json()["data"]["identity"] == "EXAMPLE\\jdoe"
    assert fake_nav.identities == ["EXAMPLE\\jdoe"]


def test_invalid_credentials_are_rejected(client: TestClient, fake_nav: FakeNavClient) -> None:
    fake_nav.count_error = NavAuthenticationError()

    response = login(client)

    assert_error(response, 401, "INVALID_CREDENTIALS")
    assert VALID_PASSWORD not in response.text
    assert client.app.state.session_manager._sessions == {}


def test_nav_authorization_failure_is_forbidden(
    client: TestClient, fake_nav: FakeNavClient
) -> None:
    fake_nav.count_error = NavAuthorizationError()

    response = login(client)

    assert_error(response, 403, "UNAUTHORIZED")


def test_nav_failure_during_login_returns_bad_gateway(
    client: TestClient, fake_nav: FakeNavClient
) -> None:
    fake_nav.count_error = NavSoapError()

    response = login(client)

    assert_error(response, 502, "UPSTREAM_ERROR")
    assert client.app.state.session_manager._sessions == {}


def test_login_validation_errors_use_error_envelope(client: TestClient) -> None:
    response = client.post(LOGIN_URL, json={"username": "jdoe"})

    body = assert_error(response, 422, "VALIDATION_ERROR")
    fields = {item["field"] for item in body["details"]}
    assert any(field.endswith("password") for field in fields)


def test_blank_username_is_rejected(client: TestClient) -> None:
    response = login(client, username="   ")

    assert_error(response, 422, "VALIDATION_ERROR")


def test_login_rate_limit_blocks_after_five_failures(
    client: TestClient, fake_nav: FakeNavClient
) -> None:
    fake_nav.count_error = NavAuthenticationError()

    for _ in range(5):
        assert login(client).status_code == 401

    blocked = login(client)
    body = assert_error(blocked, 429, "RATE_LIMITED")
    assert int(blocked.headers["Retry-After"]) > 0
    assert isinstance(body["details"], type(None))


def test_successful_login_resets_failure_counter(
    client: TestClient, fake_nav: FakeNavClient
) -> None:
    fake_nav.count_error = NavAuthenticationError()
    for _ in range(4):
        assert login(client).status_code == 401
    fake_nav.count_error = None
    assert login(client).status_code == 200

    fake_nav.count_error = NavAuthenticationError()
    for _ in range(4):
        assert login(client).status_code == 401


def test_logout_revokes_the_token(client: TestClient, auth_headers: dict[str, str]) -> None:
    logout = client.post("/api/v1/auth/logout", headers=auth_headers)

    assert logout.status_code == 200
    assert logout.json()["data"] == {"logged_out": True, "sessions_stopped": 0}

    replay = client.get("/api/v1/approvals/count", headers=auth_headers)
    assert_error(replay, 401, "SESSION_EXPIRED")


def test_logout_stops_nav_web_sessions_and_reports_the_count(
    client: TestClient, fake_nav: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    fake_nav.stopped_sessions = 2

    logout = client.post("/api/v1/auth/logout", headers=auth_headers)

    assert logout.status_code == 200
    assert logout.json()["data"] == {"logged_out": True, "sessions_stopped": 2}
    assert operations(fake_nav)[-1] == "end_my_web_sessions"
    assert fake_nav.identities[-1] == "EXAMPLE\\jdoe"


def test_logout_revokes_the_token_even_when_nav_cleanup_fails(
    client: TestClient, fake_nav: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    fake_nav.end_sessions_error = NavSoapError()

    logout = client.post("/api/v1/auth/logout", headers=auth_headers)

    assert logout.status_code == 200
    assert logout.json()["data"] == {"logged_out": True, "sessions_stopped": 0}
    replay = client.get("/api/v1/approvals/count", headers=auth_headers)
    assert_error(replay, 401, "SESSION_EXPIRED")


def test_missing_token_is_rejected(client: TestClient) -> None:
    response = client.get("/api/v1/approvals/count")

    assert_error(response, 401, "AUTHENTICATION_REQUIRED")


def test_wrong_authentication_scheme_is_rejected(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    token = auth_headers["Authorization"].removeprefix("Bearer ")
    response = client.get(
        "/api/v1/approvals/count",
        headers={"Authorization": f"Basic {token}"},
    )

    assert_error(response, 401, "AUTHENTICATION_REQUIRED")


def test_unsafe_order_numbers_are_rejected_by_validation(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.get("/api/v1/approvals/19PO%20DROP", headers=auth_headers)

    assert_error(response, 422, "VALIDATION_ERROR")


def test_expired_idle_session_is_rejected(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    manager = client.app.state.session_manager
    now = manager._clock()
    manager._clock = lambda: now + 901

    response = client.get("/api/v1/approvals/count", headers=auth_headers)

    assert_error(response, 401, "SESSION_EXPIRED")


def test_nav_authentication_failure_invalidates_session(
    client: TestClient, fake_nav: FakeNavClient, auth_headers: dict[str, str]
) -> None:
    fake_nav.count_error = NavAuthenticationError()

    first = client.get("/api/v1/approvals/count", headers=auth_headers)
    assert_error(first, 401, "REAUTH_REQUIRED")
    assert "log in again" in first.json()["message"].casefold()

    second = client.get("/api/v1/approvals/count", headers=auth_headers)
    assert_error(second, 401, "SESSION_EXPIRED")

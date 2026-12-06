import hashlib

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import SessionExpiredError
from app.services.nav_soap_client import NavCredentials
from app.services.session_store import SessionManager


class Clock:
    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def manager(settings: Settings, clock: Clock) -> SessionManager:
    return SessionManager(settings, clock=clock)


def credentials(password: str = "s3cret-pass") -> NavCredentials:
    return NavCredentials(
        username="seare.misgana",
        domain="ABG",
        password=SecretStr(password),
    )


def test_create_returns_opaque_token_and_ttl(manager: SessionManager) -> None:
    token, expires_in = manager.create(credentials())

    assert len(token) >= 43
    assert expires_in == 900
    assert token not in manager._sessions
    assert hashlib.sha256(token.encode("utf-8")).hexdigest() in manager._sessions


def test_password_is_encrypted_at_rest(manager: SessionManager) -> None:
    token, _ = manager.create(credentials())
    record = manager._sessions[hashlib.sha256(token.encode()).hexdigest()]

    assert b"s3cret-pass" not in record.encrypted_password
    assert b"s3cret-pass" not in repr(record).encode()
    assert manager.resolve(token).password.get_secret_value() == "s3cret-pass"


def test_resolve_returns_original_credentials(manager: SessionManager) -> None:
    token, _ = manager.create(credentials())

    resolved = manager.resolve(token)

    assert resolved.username == "seare.misgana"
    assert resolved.domain == "ABG"
    assert resolved.nav_identity == "ABG\\seare.misgana"
    assert resolved.password.get_secret_value() == "s3cret-pass"


def test_resolve_unknown_token_is_expired(manager: SessionManager) -> None:
    with pytest.raises(SessionExpiredError):
        manager.resolve("not-a-real-token")


def test_session_expires_after_idle_timeout(
    manager: SessionManager, clock: Clock
) -> None:
    token, _ = manager.create(credentials())
    clock.advance(899)
    assert manager.resolve(token).username == "seare.misgana"

    clock.advance(901)

    with pytest.raises(SessionExpiredError):
        manager.resolve(token)
    assert manager._sessions == {}


def test_activity_extends_idle_timeout(manager: SessionManager, clock: Clock) -> None:
    token, _ = manager.create(credentials())
    for _ in range(10):
        clock.advance(600)
        manager.resolve(token)

    assert manager.remaining_seconds(token) == 900


def test_session_expires_at_absolute_lifetime(
    manager: SessionManager, clock: Clock
) -> None:
    token, _ = manager.create(credentials())

    for _ in range(32):
        clock.advance(899)
        assert manager.resolve(token).username == "seare.misgana"

    clock.advance(600)
    with pytest.raises(SessionExpiredError):
        manager.resolve(token)


def test_revoke_invalidates_token(manager: SessionManager) -> None:
    token, _ = manager.create(credentials())

    manager.revoke(token)

    with pytest.raises(SessionExpiredError):
        manager.resolve(token)


def test_remaining_seconds_is_zero_for_unknown_token(manager: SessionManager) -> None:
    assert manager.remaining_seconds("missing") == 0


def test_sessions_are_independent(manager: SessionManager) -> None:
    first, _ = manager.create(credentials("first-pass"))
    second, _ = manager.create(credentials("second-pass"))

    manager.revoke(first)

    assert manager.resolve(second).password.get_secret_value() == "second-pass"
    with pytest.raises(SessionExpiredError):
        manager.resolve(first)


def test_expired_sessions_are_purged_on_create(
    manager: SessionManager, clock: Clock
) -> None:
    first, _ = manager.create(credentials())
    clock.advance(5_000)
    manager.create(credentials("another-pass"))

    assert len(manager._sessions) == 1
    hashed = hashlib.sha256(first.encode()).hexdigest()
    assert hashed not in manager._sessions

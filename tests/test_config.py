from urllib.parse import quote

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import Settings

VALID_KEY = Fernet.generate_key().decode()


def make_settings(**overrides) -> Settings:
    values = {
        "nav_base_url": "http://nav.test:7047/",
        "nav_instance": "TEST",
        "nav_company": "Test Company",
        "session_encryption_key": VALID_KEY,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_service_url_is_built_and_quoted() -> None:
    settings = make_settings()

    assert settings.nav_base_url == "http://nav.test:7047"
    assert settings.nav_service_url == (
        "http://nav.test:7047/TEST/WS/Test%20Company/Codeunit/PurchaseApprovalAPI"
    )


def test_service_url_override_wins() -> None:
    override = "http://other/NAV/WS/Company/Codeunit/PurchaseApprovalAPI"
    settings = make_settings(nav_soap_url=override)

    assert settings.nav_service_url == override


def test_blank_override_is_ignored() -> None:
    settings = make_settings(nav_soap_url="   ")

    assert settings.nav_soap_url is None


def test_duration_properties() -> None:
    settings = make_settings(session_ttl_minutes=20, session_absolute_hours=4)

    assert settings.nav_timeout == (5.0, 30.0)
    assert settings.session_ttl_seconds == 1200
    assert settings.session_absolute_seconds == 14_400


def test_environment_variables_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NAV_BASE_URL", "https://nav.example")
    monkeypatch.setenv("NAV_INSTANCE", "INSTANCE")
    monkeypatch.setenv("NAV_COMPANY", "COMPANY")
    monkeypatch.setenv("SESSION_ENCRYPTION_KEY", VALID_KEY)
    monkeypatch.setenv("NAV_MAX_CONCURRENCY", "4")
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example"]')

    settings = Settings(_env_file=None)

    assert settings.nav_max_concurrency == 4
    assert settings.cors_origins == ["https://app.example"]
    assert settings.nav_service_url == (
        "https://nav.example/INSTANCE/WS/COMPANY/Codeunit/PurchaseApprovalAPI"
    )


def test_invalid_fernet_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(session_encryption_key="not-a-key")


def test_invalid_base_url_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(nav_base_url="nav.test:7047")


def test_invalid_concurrency_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(nav_max_concurrency=0)


def test_absolute_lifetime_must_exceed_idle_timeout() -> None:
    with pytest.raises(ValidationError):
        make_settings(session_ttl_minutes=90, session_absolute_hours=1)


def test_log_level_is_normalized() -> None:
    settings = make_settings(log_level="debug")

    assert settings.log_level == "DEBUG"


def test_api_prefix_is_normalized() -> None:
    settings = make_settings(api_v1_prefix="api/v2/")

    assert settings.api_v1_prefix == "/api/v2"


def test_special_characters_in_company_are_encoded() -> None:
    settings = make_settings(nav_company="Example Company/Test")

    assert quote("Example Company/Test", safe="") in settings.nav_service_url

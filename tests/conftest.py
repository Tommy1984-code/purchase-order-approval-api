from collections.abc import Iterator
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.fakes import FakeNavClient


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        nav_base_url="http://nav.test:7047",
        nav_instance="TEST",
        nav_company="Test Company",
        auth_default_domain="ABG",
        session_encryption_key=Fernet.generate_key().decode(),
        log_level="WARNING",
        login_rate_limit_attempts=5,
        login_rate_limit_window_seconds=900,
    )


@pytest.fixture
def fake_nav() -> FakeNavClient:
    return FakeNavClient()


@pytest.fixture
def client(settings: Settings, fake_nav: FakeNavClient) -> Iterator[TestClient]:
    app = create_app(settings=settings, nav_client=fake_nav)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={
            "domain": "ABG",
            "username": "seare.misgana",
            "password": "correct-horse-battery-staple",
        },
    )
    assert response.status_code == 200, response.text
    token = response.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def sample_orders() -> dict[int, dict[str, Any]]:
    return {
        1: {
            "order_no": "19PO-000351",
            "vendor": "Bantayehu Alamirew",
            "posting_date": "2026-12-04",
            "total_amount": 68.82,
            "line_count": 1,
        },
        2: {
            "order_no": "19PO-000350",
            "vendor": "Bantayehu Alamirew",
            "posting_date": "2026-12-03",
            "total_amount": 75.39,
            "line_count": 2,
        },
    }


@pytest.fixture
def sample_lines() -> dict[str, list[dict[str, Any]]]:
    return {
        "19PO-000351": [
            {
                "item_no": "200008",
                "description": "Preform 12.8gm Blue",
                "quantity": 22,
                "amount_including_vat": 68.82,
            }
        ],
        "19PO-000350": [
            {
                "item_no": "200008",
                "description": "Preform 12.8gm Blue",
                "quantity": 10,
                "amount_including_vat": 35.10,
            },
            {
                "item_no": "200009",
                "description": "Cap 28mm White",
                "quantity": 12,
                "amount_including_vat": 40.29,
            },
        ],
    }

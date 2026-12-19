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
        auth_default_domain="EXAMPLE",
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
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client


@pytest.fixture
def auth_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/login",
        json={
            "domain": "EXAMPLE",
            "username": "jdoe",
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
            "order_no": "PO-1001",
            "vendor": "Acme Supplies",
            "posting_date": "2026-12-04",
            "total_amount": 68.82,
            "line_count": 1,
        },
        2: {
            "order_no": "PO-1002",
            "vendor": "Acme Supplies",
            "posting_date": "2026-12-03",
            "total_amount": 75.39,
            "line_count": 2,
        },
    }


@pytest.fixture
def sample_history() -> dict[str, dict[str, Any]]:
    return {
        "PO-1001": {
            "order_no": "PO-1001",
            "sender_id": r"EXAMPLE\jdoe",
            "approval_history": [
                {
                    "sequence_no": 1,
                    "approver_id": "supervisor",
                    "status": "Approved",
                },
                {
                    "sequence_no": 2,
                    "approver_id": "procurement manager",
                    "status": "Open",
                },
            ],
        }
    }


@pytest.fixture
def sample_purchase_history() -> dict[tuple[str, int], dict[str, Any]]:
    return {
        ("PO-1001", 1): {
            "previous_purchase": {
                "vendor": "Berbero Petro Chemical plc",
                "item": "A4 Paper",
                "posting_date": "2017-03-03",
                "quantity": 51359,
                "total_price": 57290.96,
            }
        },
        ("PO-1002", 2): {"previous_purchase": None},
    }


@pytest.fixture
def sample_lines() -> dict[str, list[dict[str, Any]]]:
    return {
        "PO-1001": [
            {
                "item_no": "10000",
                "description": "A4 Paper",
                "quantity": 22,
                "unit_of_measure": "PCS",
                "location_code": "10-A-RM-W",
                "current_inventory": 18,
                "current_unit_cost": 2.72,
                "previous_unit_cost": 2.55,
                "amount_including_vat": 68.82,
            }
        ],
        "PO-1002": [
            {
                "item_no": "10000",
                "description": "A4 Paper",
                "quantity": 10,
                "unit_of_measure": "PCS",
                "location_code": "10-A-RM-W",
                "current_inventory": 0,
                "current_unit_cost": 3.19,
                "previous_unit_cost": 3.05,
                "amount_including_vat": 35.10,
            },
            {
                "item_no": "20000",
                "description": "Printer Ink",
                "quantity": 12,
                "unit_of_measure": "BOX",
                "location_code": "20-B-SH-1",
                "current_inventory": 24.5,
                "current_unit_cost": 2.65,
                "previous_unit_cost": 2.60,
                "amount_including_vat": 40.29,
            },
        ],
    }

"""顾客/商家自助注册与角色会话的回归测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.app.main as main
from backend.app.accounts import MemoryAccountRepository
from backend.app.security import RateLimiter, generate_password_hash
from backend.app.settings import Settings


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(
        main,
        "settings",
        Settings(
            environment="test",
            api_auth_token="account-registration-test-api-token-32",
            admin_password_hash=generate_password_hash("registered-admin-password"),
            admin_session_secret="account-registration-test-secret-at-least-32",
            allowed_origins=("http://127.0.0.1:5173",),
            api_rate_limit_per_minute=60,
            admin_login_rate_limit_per_minute=5,
            admin_session_ttl_seconds=3_600,
        ),
    )
    monkeypatch.setattr(main, "rate_limiter", RateLimiter())
    accounts = MemoryAccountRepository()
    accounts.create("admin_demo", generate_password_hash("registered-admin-password"), "admin", "active")
    monkeypatch.setattr(main, "account_repository", accounts)
    return TestClient(main.app)


def test_customer_can_register_then_login_with_the_selected_role(client: TestClient) -> None:
    registered = client.post(
        "/api/auth/register",
        json={"username": "customer-lin", "password": "safe-customer-pass", "role": "customer"},
    )
    duplicate = client.post(
        "/api/auth/register",
        json={"username": "Customer-Lin", "password": "another-safe-pass", "role": "customer"},
    )
    login = client.post(
        "/api/auth/login",
        json={"username": "customer-lin", "password": "safe-customer-pass", "role": "customer"},
    )

    assert registered.status_code == 201
    assert registered.json()["role"] == "customer"
    assert "HttpOnly" in registered.headers["set-cookie"]
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "account_exists"
    assert login.status_code == 200
    assert login.json()["username"] == "customer-lin"


def test_registered_merchant_can_open_the_merchant_workspace(client: TestClient) -> None:
    registered = client.post(
        "/api/auth/register",
        json={"username": "merchant-wang", "password": "safe-merchant-pass", "role": "merchant"},
    )
    admin_login = client.post("/api/auth/login", json={"username": "admin_demo", "password": "registered-admin-password", "role": "admin"})
    approved = client.post("/api/admin/merchants/approve", json={"username": "merchant-wang"})
    merchant_login = client.post(
        "/api/auth/login",
        json={"username": "merchant-wang", "password": "safe-merchant-pass", "role": "merchant"},
    )
    overview = client.get("/api/admin/orders/overview")

    assert registered.status_code == 201
    assert registered.json()["role"] == "merchant"
    assert registered.json()["authenticated"] is False
    assert registered.json()["account_status"] == "pending"
    assert admin_login.status_code == 200
    assert approved.json()["account_status"] == "active"
    assert merchant_login.status_code == 200
    assert overview.status_code == 200
    # A newly approved merchant has a separate workspace but sees only orders
    # assigned to that merchant, not the global demonstration catalogue.
    assert overview.json()["pending_items"] == []


def test_disabling_an_account_invalidates_an_existing_merchant_session(client: TestClient) -> None:
    merchant_client = TestClient(main.app)
    assert client.post(
        "/api/auth/register",
        json={"username": "merchant-stop", "password": "safe-merchant-pass", "role": "merchant"},
    ).status_code == 201
    assert client.post("/api/auth/login", json={"username": "admin_demo", "password": "registered-admin-password", "role": "admin"}).status_code == 200
    assert client.post("/api/admin/merchants/approve", json={"username": "merchant-stop"}).status_code == 200
    assert merchant_client.post(
        "/api/auth/login",
        json={"username": "merchant-stop", "password": "safe-merchant-pass", "role": "merchant"},
    ).status_code == 200
    assert merchant_client.get("/api/admin/orders/overview").status_code == 200

    disabled = client.post(
        "/api/admin/accounts/status",
        json={"username": "merchant-stop", "account_status": "disabled"},
    )

    assert disabled.status_code == 200
    assert disabled.json()["account_status"] == "disabled"
    assert merchant_client.get("/api/admin/orders/overview").status_code == 401


def test_logout_revokes_the_current_signed_session_on_the_server(client: TestClient) -> None:
    assert client.post(
        "/api/auth/login",
        json={"username": "admin_demo", "password": "registered-admin-password", "role": "admin"},
    ).status_code == 200
    assert client.get("/api/admin/accounts").status_code == 200
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/admin/accounts").status_code == 401

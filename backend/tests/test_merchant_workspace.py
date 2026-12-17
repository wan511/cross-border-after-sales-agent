"""顾客转人工与商家工作台的端到端接口回归测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.app.main as main
from backend.app.accounts import MemoryAccountRepository
from backend.app.catalog import MemoryProductRepository
from backend.app.repository import MemoryAfterSalesRepository
from backend.app.security import RateLimiter, generate_password_hash
from backend.app.settings import Settings


PASSWORD = "merchant-workspace-test-password"
SESSION_SECRET = "merchant-workspace-test-secret-at-least-32"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    settings = Settings(
        environment="test",
        api_auth_token="merchant-workspace-test-api-token-at-least-32",
        admin_password_hash=generate_password_hash(PASSWORD),
        admin_session_secret=SESSION_SECRET,
        allowed_origins=("http://127.0.0.1:5173",),
        api_rate_limit_per_minute=60,
        admin_login_rate_limit_per_minute=5,
        admin_session_ttl_seconds=3_600,
    )
    monkeypatch.setattr(main, "settings", settings)
    monkeypatch.setattr(main, "rate_limiter", RateLimiter())
    accounts = MemoryAccountRepository()
    accounts.create("admin_demo", generate_password_hash("admin-demo-password"), "admin", "active")
    accounts.create("merchant_nova", generate_password_hash(PASSWORD), "merchant", "active")
    accounts.create("merchant_luna", generate_password_hash(PASSWORD), "merchant", "active")
    accounts.create("customer_chen", generate_password_hash("customer-demo-password"), "customer", "active")
    accounts.create("customer_liu", generate_password_hash("customer-demo-password"), "customer", "active")
    monkeypatch.setattr(main, "after_sales_repository", MemoryAfterSalesRepository())
    monkeypatch.setattr(main, "account_repository", accounts)
    monkeypatch.setattr(main, "product_repository", MemoryProductRepository())
    return TestClient(main.app)


def test_customer_handoff_can_be_claimed_replied_to_and_archived(client: TestClient) -> None:
    merchant_client = TestClient(main.app)
    session_id = "browser-session-6c10d703"
    assert client.post(
        "/api/auth/login",
        json={"username": "customer_chen", "password": "customer-demo-password", "role": "customer"},
    ).status_code == 200
    created = client.post(
        "/api/customer/handoffs",
        json={
            "session_id": session_id,
            "order_number": "ORD-100001",
            "merchant_username": "merchant_nova",
            "language": "zh",
            "messages": [
                {"sender_role": "assistant", "content": "我可以帮你查询订单。"},
                {"sender_role": "customer", "content": "我的手机号是 13800138000，请人工处理。"},
            ],
        },
    )

    assert created.status_code == 201
    ticket_id = created.json()["ticket_id"]
    assert created.json()["status"] == "queued"
    assert "13800138000" not in created.json()["messages"][1]["content"]
    with client.websocket_connect(
        f"/ws/customer/handoffs/{ticket_id}", headers={"origin": "http://127.0.0.1:5173"}
    ) as websocket:
        update = websocket.receive_json()
    assert update["type"] == "handoff_update"
    assert update["data"]["ticket_id"] == ticket_id

    assert merchant_client.post(
        "/api/auth/login",
        json={"username": "merchant_nova", "password": PASSWORD, "role": "merchant"},
    ).status_code == 200
    queued = merchant_client.get("/api/admin/handoffs")
    assert queued.status_code == 200
    assert queued.json()[0]["ticket_id"] == ticket_id

    claimed = merchant_client.post(
        f"/api/admin/handoffs/{ticket_id}/claim",
        json={"agent_name": "merchant_nova"},
    )
    assert claimed.status_code == 200
    assert client.get(f"/api/customer/handoffs/{ticket_id}").json()["status"] == "claimed"

    merchant_reply = merchant_client.post(
        f"/api/admin/handoffs/{ticket_id}/messages",
        json={"agent_name": "merchant_nova", "content": "您好，我已接手该会话。"},
    )
    assert merchant_reply.status_code == 200
    customer_reply = client.post(
        f"/api/customer/handoffs/{ticket_id}/messages",
        json={"content": "谢谢，问题已解决。"},
    )
    assert customer_reply.status_code == 200

    completed = merchant_client.post(
        f"/api/admin/handoffs/{ticket_id}/complete",
        json={"agent_name": "merchant_nova"},
    )
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    archive = merchant_client.get("/api/admin/handoffs")
    assert archive.json()[0]["status"] == "completed"
    assert len(merchant_client.get(f"/api/admin/handoffs/{ticket_id}/messages").json()) == 4


def test_customer_websocket_receives_a_change_event_without_server_side_polling(client: TestClient) -> None:
    customer = client
    merchant = TestClient(main.app)
    assert customer.post(
        "/api/auth/login",
        json={"username": "customer_chen", "password": "customer-demo-password", "role": "customer"},
    ).status_code == 200
    created = customer.post(
        "/api/customer/handoffs",
        json={"order_number": "ORD-100001", "merchant_username": "merchant_nova", "language": "zh"},
    )
    ticket_id = created.json()["ticket_id"]
    assert merchant.post(
        "/api/auth/login",
        json={"username": "merchant_nova", "password": PASSWORD, "role": "merchant"},
    ).status_code == 200

    with customer.websocket_connect(
        f"/ws/customer/handoffs/{ticket_id}", headers={"origin": "http://127.0.0.1:5173"}
    ) as websocket:
        assert websocket.receive_json()["data"]["status"] == "queued"
        assert merchant.post(
            f"/api/admin/handoffs/{ticket_id}/claim", json={"agent_name": "merchant_nova"}
        ).status_code == 200
        assert websocket.receive_json()["data"]["status"] == "claimed"


def test_merchant_order_overview_groups_shipped_and_pending_items(client: TestClient) -> None:
    assert client.post(
        "/api/auth/login",
        json={"username": "merchant_nova", "password": PASSWORD, "role": "merchant"},
    ).status_code == 200

    response = client.get("/api/admin/orders/overview")

    assert response.status_code == 200
    body = response.json()
    assert sum(item["quantity"] for item in body["shipped_items"]) == 6
    assert sum(item["quantity"] for item in body["pending_items"]) == 0
    assert {item["order_number"] for item in body["shipped_items"]} == {"ORD-100001", "ORD-100003"}


def test_merchant_can_publish_and_only_list_own_products(client: TestClient) -> None:
    assert client.post(
        "/api/auth/login",
        json={"username": "merchant_nova", "password": PASSWORD, "role": "merchant"},
    ).status_code == 200

    created = client.post(
        "/api/merchant/products",
        json={
            "name": "可折叠旅行收纳箱",
            "description": "轻量防泼水，适合短途出行。",
            "price_cents": 12900,
            "stock_quantity": 24,
            "merchant_username": "merchant_luna",
        },
    )

    assert created.status_code == 201
    assert created.json() == {
        "product_id": "PRD-000001",
        "name": "可折叠旅行收纳箱",
        "description": "轻量防泼水，适合短途出行。",
        "price_cents": 12900,
        "stock_quantity": 24,
        "status": "active",
        "created_at": created.json()["created_at"],
    }
    assert client.get("/api/merchant/products").json()[0]["product_id"] == "PRD-000001"

    other_merchant = TestClient(main.app)
    assert other_merchant.post(
        "/api/auth/login",
        json={"username": "merchant_luna", "password": PASSWORD, "role": "merchant"},
    ).status_code == 200
    assert other_merchant.get("/api/merchant/products").json() == []
    assert other_merchant.post(
        "/api/merchant/products",
        json={"name": "价格无效", "price_cents": 0, "stock_quantity": 1},
    ).status_code == 422


def test_high_priority_handoffs_are_sorted_first_and_include_an_sla(client: TestClient) -> None:
    merchant_client = TestClient(main.app)
    assert client.post(
        "/api/auth/login",
        json={"username": "customer_chen", "password": "customer-demo-password", "role": "customer"},
    ).status_code == 200
    normal = client.post(
        "/api/customer/handoffs",
        json={"session_id": "browser-session-normal", "order_number": "ORD-100001", "merchant_username": "merchant_nova", "language": "en", "priority": "normal"},
    )
    high = client.post(
        "/api/customer/handoffs",
        json={"session_id": "browser-session-high", "order_number": "ORD-100001", "merchant_username": "merchant_nova", "language": "en", "priority": "high"},
    )

    assert normal.status_code == 201
    assert normal.json()["priority"] == "normal"
    assert normal.json()["sla_due_at"]
    assert high.status_code == 201
    assert high.json()["priority"] == "high"
    assert high.json()["sla_due_at"]

    assert merchant_client.post(
        "/api/auth/login",
        json={"username": "merchant_nova", "password": PASSWORD, "role": "merchant"},
    ).status_code == 200
    queue = merchant_client.get("/api/admin/handoffs")

    assert queue.status_code == 200
    assert [ticket["ticket_id"] for ticket in queue.json()] == [
        high.json()["ticket_id"],
        normal.json()["ticket_id"],
    ]


def test_administrator_and_merchants_are_separate_and_handoffs_are_isolated(client: TestClient) -> None:
    """A customer can work with both merchants, but a handoff is visible only to its chosen merchant."""

    admin_client = TestClient(main.app)
    customer_chen = TestClient(main.app)
    customer_liu = TestClient(main.app)
    merchant_nova = TestClient(main.app)
    merchant_luna = TestClient(main.app)

    assert admin_client.post(
        "/api/auth/login",
        json={"username": "admin_demo", "password": "admin-demo-password", "role": "admin"},
    ).status_code == 200
    assert admin_client.get("/api/admin/accounts").status_code == 200
    assert admin_client.get("/api/admin/handoffs").status_code == 401

    assert customer_chen.post(
        "/api/auth/login",
        json={"username": "customer_chen", "password": "customer-demo-password", "role": "customer"},
    ).status_code == 200
    assert customer_liu.post(
        "/api/auth/login",
        json={"username": "customer_liu", "password": "customer-demo-password", "role": "customer"},
    ).status_code == 200
    assert {order["merchant_username"] for order in customer_chen.get("/api/customer/orders").json()} == {
        "merchant_nova",
        "merchant_luna",
    }
    assert {order["merchant_username"] for order in customer_liu.get("/api/customer/orders").json()} == {
        "merchant_nova",
        "merchant_luna",
    }

    created = customer_chen.post(
        "/api/customer/handoffs",
        json={
            "session_id": "customer-chen-multi-merchant-session",
            "order_number": "ORD-100001",
            "merchant_username": "merchant_nova",
            "language": "zh",
        },
    )
    assert created.status_code == 201
    ticket_id = created.json()["ticket_id"]

    assert merchant_luna.post(
        "/api/auth/login",
        json={"username": "merchant_luna", "password": PASSWORD, "role": "merchant"},
    ).status_code == 200
    assert merchant_luna.get("/api/admin/handoffs").json() == []
    assert merchant_luna.post(
        f"/api/admin/handoffs/{ticket_id}/claim",
        json={"agent_name": "merchant_luna"},
    ).status_code == 409

    assert merchant_nova.post(
        "/api/auth/login",
        json={"username": "merchant_nova", "password": PASSWORD, "role": "merchant"},
    ).status_code == 200
    queue = merchant_nova.get("/api/admin/handoffs")
    assert [ticket["ticket_id"] for ticket in queue.json()] == [ticket_id]
    assert merchant_nova.post(
        f"/api/admin/handoffs/{ticket_id}/claim",
        json={"agent_name": "merchant_nova"},
    ).status_code == 200


def test_customer_can_resume_an_existing_handoff_after_signing_in_again(client: TestClient) -> None:
    """Handoffs belong to the customer account rather than a disposable browser session identifier."""

    username = "customer_chen"
    password = "customer-demo-password"
    original_session = "browser-session-before-relogin"
    assert client.post(
        "/api/auth/login",
        json={"username": username, "password": password, "role": "customer"},
    ).status_code == 200
    created = client.post(
        "/api/customer/handoffs",
        json={
            "session_id": original_session,
            "order_number": "ORD-100001",
            "merchant_username": "merchant_nova",
            "language": "zh",
        },
    )
    assert created.status_code == 201
    ticket_id = created.json()["ticket_id"]

    resumed_customer = TestClient(main.app)
    assert resumed_customer.post(
        "/api/auth/login",
        json={"username": username, "password": password, "role": "customer"},
    ).status_code == 200
    restored = resumed_customer.get("/api/customer/handoffs")
    assert [ticket["ticket_id"] for ticket in restored.json()] == [ticket_id]
    assert resumed_customer.get(f"/api/customer/handoffs/{ticket_id}").status_code == 200

    merchant_client = TestClient(main.app)
    assert merchant_client.post(
        "/api/auth/login",
        json={"username": "merchant_nova", "password": PASSWORD, "role": "merchant"},
    ).status_code == 200
    assert merchant_client.post(
        f"/api/admin/handoffs/{ticket_id}/claim",
        json={"agent_name": "merchant_nova"},
    ).status_code == 200
    resumed_message = resumed_customer.post(
        f"/api/customer/handoffs/{ticket_id}/messages",
        json={"content": "我重新登录后继续补充问题。"},
    )
    assert resumed_message.status_code == 200


def test_handoff_requires_a_customer_owned_order_from_the_selected_merchant(client: TestClient) -> None:
    """The API, not only the UI selector, enforces the customer/order/merchant relation."""

    assert client.post(
        "/api/auth/login",
        json={"username": "customer_chen", "password": "customer-demo-password", "role": "customer"},
    ).status_code == 200

    wrong_merchant = client.post(
        "/api/customer/handoffs",
        json={"order_number": "ORD-100002", "merchant_username": "merchant_nova", "language": "zh"},
    )
    foreign_order = client.post(
        "/api/customer/handoffs",
        json={"order_number": "ORD-100003", "merchant_username": "merchant_nova", "language": "zh"},
    )
    valid = client.post(
        "/api/customer/handoffs",
        json={"order_number": "ORD-100002", "merchant_username": "merchant_luna", "language": "zh"},
    )

    assert wrong_merchant.status_code == 403
    assert wrong_merchant.json()["detail"]["code"] == "merchant_order_mismatch"
    assert foreign_order.status_code == 404
    assert valid.status_code == 201
    assert valid.json()["order_number"] == "ORD-100002"


def test_customer_can_cancel_or_rate_a_ticket_and_admin_can_audit_the_lifecycle(client: TestClient) -> None:
    customer = TestClient(main.app)
    merchant = TestClient(main.app)
    admin = TestClient(main.app)
    assert customer.post("/api/auth/login", json={"username": "customer_chen", "password": "customer-demo-password", "role": "customer"}).status_code == 200
    created = customer.post("/api/customer/handoffs", json={"order_number": "ORD-100002", "merchant_username": "merchant_luna", "language": "zh"})
    ticket_id = created.json()["ticket_id"]
    assert customer.post(f"/api/customer/handoffs/{ticket_id}/cancel").json()["status"] == "cancelled"

    completed_source = customer.post("/api/customer/handoffs", json={"order_number": "ORD-100002", "merchant_username": "merchant_luna", "language": "zh"})
    completed_id = completed_source.json()["ticket_id"]
    assert merchant.post("/api/auth/login", json={"username": "merchant_luna", "password": PASSWORD, "role": "merchant"}).status_code == 200
    assert merchant.post(f"/api/admin/handoffs/{completed_id}/claim", json={"agent_name": "merchant_luna"}).status_code == 200
    completed = merchant.post(f"/api/admin/handoffs/{completed_id}/complete", json={"agent_name": "merchant_luna", "resolution_note": "已完成退款说明"})
    assert completed.json()["status"] == "completed"
    assert completed.json()["resolution_note"] == "已完成退款说明"
    rated = customer.post(f"/api/customer/handoffs/{completed_id}/rating", json={"rating": 5, "feedback": "处理很快"})
    assert rated.status_code == 200
    assert rated.json()["customer_rating"] == 5

    assert admin.post("/api/auth/login", json={"username": "admin_demo", "password": "admin-demo-password", "role": "admin"}).status_code == 200
    events = admin.get("/api/admin/audit-events").json()
    assert {"handoff_created", "handoff_cancelled", "handoff_completed", "handoff_rated"}.issubset({event["event_type"] for event in events})

"""Corrupt local demonstration data must fail safely instead of leaking a 500."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.app.main as main
from backend.app import orders
from backend.app.knowledge import KnowledgeDataUnavailableError


def test_invalid_orders_file_returns_a_controlled_service_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    broken_orders = tmp_path / "orders.json"
    broken_orders.write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(orders, "ORDERS_FILE", broken_orders)
    client = TestClient(main.app)

    response = client.post("/api/orders/query", json={"order_number": "ORD-100001"})
    readiness = client.get("/api/health/ready")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "orders_data_unavailable"
    assert readiness.status_code == 503


def test_unreadable_knowledge_data_falls_back_without_an_unhandled_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_search(*_args, **_kwargs):
        raise KnowledgeDataUnavailableError("broken source")

    monkeypatch.setattr(main, "search_knowledge", fail_search)
    client = TestClient(main.app)

    response = client.post("/api/chat", json={"question": "旅行收纳包是什么材质？"})

    assert response.status_code == 200
    assert response.json()["category"] == "fallback"
    assert response.json()["tool_calls"] == ["safe_refusal"]

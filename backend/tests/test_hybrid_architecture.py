"""分层模型、混合检索、热更新、指标和 WebSocket 的架构验收。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.knowledge import HybridKnowledgeIndex
from backend.app.model_router import LayeredModelRouter
from backend.app.main import app


def test_hybrid_index_combines_bm25_vector_and_rrf() -> None:
    index = HybridKnowledgeIndex(Path("data/knowledge"))

    matches = index.search("旅行收纳包是什么材质？", language="zh")

    assert matches
    assert matches[0].chunk.section == "旅行收纳包"
    assert matches[0].bm25_score > 0
    assert matches[0].rrf_score > 0


def test_hybrid_index_detects_knowledge_file_changes_without_restart(tmp_path: Path) -> None:
    knowledge_file = tmp_path / "guide.md"
    knowledge_file.write_text("# Guide\n\n## Delivery\n\nShipping to Mars is unavailable.", encoding="utf-8")
    index = HybridKnowledgeIndex(tmp_path)
    first_generation = index.generation

    first = index.search("Shipping to Mars", language="en")
    knowledge_file.write_text("# Guide\n\n## Delivery\n\nShipping to Mars is now available.", encoding="utf-8")
    second = index.search("Shipping to Mars", language="en")

    assert first[0].chunk.content.endswith("unavailable.")
    assert second[0].chunk.content.endswith("available.")
    assert index.generation > first_generation


def test_layered_model_router_prefers_edge_for_chinese_and_kimi_for_english() -> None:
    calls: list[str] = []
    router = LayeredModelRouter(
        edge_client=lambda question: calls.append(f"edge:{question}") or "端侧回答",
        cloud_client=lambda question: calls.append(f"cloud:{question}") or "云端回答",
    )

    assert router("你们有门店吗？") == "端侧回答"
    assert router("Do you have a store?") == "云端回答"
    assert calls == ["edge:你们有门店吗？", "cloud:Do you have a store?"]


def test_websocket_reuses_controlled_chat_pipeline_and_metrics_are_scrapable() -> None:
    with TestClient(app) as client:
        with client.websocket_connect(
            "/ws/chat", headers={"origin": "http://127.0.0.1:5173"}
        ) as websocket:
            websocket.send_json({"question": "配送需要多久？"})
            response = websocket.receive_json()
        metrics = client.get("/metrics")

    assert response["category"] == "knowledge"
    assert response["performance"]["model_call_count"] == 0
    assert metrics.status_code == 200
    assert "customer_service_chat_requests_total{category=\"knowledge\"}" in metrics.text

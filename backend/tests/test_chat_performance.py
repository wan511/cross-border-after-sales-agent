"""聊天响应中各性能分段的回归测试。"""

from fastapi.testclient import TestClient

from backend.app.main import app


client = TestClient(app)


def assert_performance_shape(performance: dict[str, float | int]) -> None:
    """所有统计字段都必须存在，且耗时不能为负数。"""

    assert set(performance) == {
        "intent_recognition_ms",
        "knowledge_retrieval_ms",
        "model_generation_ms",
        "tool_call_ms",
        "total_ms",
        "model_call_count",
        "tool_call_count",
    }
    for key in (
        "intent_recognition_ms",
        "knowledge_retrieval_ms",
        "model_generation_ms",
        "tool_call_ms",
        "total_ms",
    ):
        assert performance[key] >= 0
    assert performance["model_call_count"] >= 0
    assert performance["tool_call_count"] >= 0


def test_normal_chat_records_knowledge_retrieval_without_model_or_tool_execution() -> None:
    """普通聊天优先检索知识库，不调用模型或写入人工会话。"""

    response = client.post("/api/chat", json={"question": "配送需要多久？"})

    assert response.status_code == 200
    performance = response.json()["performance"]
    assert_performance_shape(performance)
    assert performance["knowledge_retrieval_ms"] > 0
    assert performance["model_generation_ms"] == 0
    assert performance["model_call_count"] == 0
    assert performance["tool_call_count"] == 0


def test_knowledge_answer_records_retrieval_time_without_a_model_call() -> None:
    """知识库命中应记录检索耗时，并保持模型调用次数为零。"""

    response = client.post("/api/chat", json={"question": "旅行收纳包是什么材质？"})

    assert response.status_code == 200
    performance = response.json()["performance"]
    assert_performance_shape(performance)
    assert performance["knowledge_retrieval_ms"] > 0
    assert performance["model_call_count"] == 0
    assert performance["model_generation_ms"] == 0


def test_order_lookup_records_tool_time_without_a_model_call() -> None:
    """订单号规则路由应记录一次业务工具调用，而不调用模型。"""

    response = client.post("/api/chat", json={"question": "ORD-100001"})

    assert response.status_code == 200
    performance = response.json()["performance"]
    assert_performance_shape(performance)
    assert performance["tool_call_count"] == 1
    assert performance["tool_call_ms"] > 0
    assert performance["model_call_count"] == 0


def test_knowledge_miss_records_a_safe_refusal_without_a_model_attempt() -> None:
    """知识库未命中时不建单，也不记录模型尝试或生成耗时。"""

    response = client.post("/api/chat", json={"question": "你们有线下门店吗？"})

    assert response.status_code == 200
    performance = response.json()["performance"]
    assert_performance_shape(performance)
    assert performance["model_call_count"] == 0
    assert performance["model_generation_ms"] == 0
    assert performance["tool_call_count"] == 0
    assert performance["tool_call_ms"] == 0

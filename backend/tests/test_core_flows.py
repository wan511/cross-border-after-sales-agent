"""按用户旅程组织的核心功能回归测试，不改变业务实现。"""

from fastapi.testclient import TestClient

from backend.app.main import app


client = TestClient(app)


def test_chat_flow_prefers_a_knowledge_base_answer() -> None:
    """用户询问配送时，聊天接口优先返回知识库答案。"""

    response = client.post("/api/chat", json={"question": "配送需要多久？"})

    assert response.status_code == 200
    assert response.json()["category"] == "knowledge"
    assert response.json()["sources"]


def test_knowledge_retrieval_flow_returns_a_cited_answer() -> None:
    """用户询问商品材质时，应命中本地资料并返回来源引用。"""

    response = client.post("/api/chat", json={"question": "旅行收纳包是什么材质？"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "knowledge"
    assert body["sources"][0]["path"] == "data/knowledge/product_catalog.md"
    assert body["sources"][0]["section"] == "旅行收纳包"


def test_order_lookup_flow_returns_status_and_logistics_advice() -> None:
    """用户查询存在订单时，应同时获得状态和可执行的物流建议。"""

    response = client.post("/api/orders/query", json={"order_number": "ORD-100001"})

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "已发货"
    assert body["logistics_provider"] == "DHL"
    assert "物流轨迹" in body["advice"]


def test_return_policy_flow_prefers_the_knowledge_base() -> None:
    """用户询问退货政策时，优先获得可溯源的知识库答复。"""

    response = client.post("/api/chat", json={"question": "退货政策是什么？"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "knowledge"
    assert "30 天" in body["answer"]
    assert body["sources"]

"""统一聊天接口：固定 FAQ 与本地知识库的回归测试。"""

from fastapi.testclient import TestClient
import pytest

from backend.app.main import app


client = TestClient(app)


def test_chat_prefers_a_knowledge_base_answer_for_a_normal_question() -> None:
    """普通聊天先检索知识库，并返回可追溯来源。"""

    response = client.post("/api/chat", json={"question": "配送需要多久？"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "knowledge"
    assert "7 至 15 个工作日" in body["answer"]
    assert body["sources"]


def test_chat_answers_from_local_knowledge_with_source_citation() -> None:
    """资料范围内的问题应返回章节摘要及可显示的来源。"""

    response = client.post("/api/chat", json={"question": "旅行收纳包是什么材质？"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "knowledge"
    assert "100% 再生尼龙" in body["answer"]
    assert body["sources"] == [
        {
            "title": "示例商品资料",
            "section": "旅行收纳包",
            "path": "data/knowledge/product_catalog.md",
        }
    ]


def test_chat_can_match_english_terms_in_local_knowledge() -> None:
    """英文关键词也应能命中同一份本地资料。"""

    response = client.post("/api/chat", json={"question": "Which countries include Germany?"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "knowledge"
    assert body["language"] == "en"
    assert body["sources"][0]["path"] == "data/knowledge/en/store_information.md"


def test_chat_answers_arabic_from_the_arabic_knowledge_copy() -> None:
    response = client.post("/api/chat", json={"question": "هل يمكن الشحن إلى ألمانيا؟"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "knowledge"
    assert body["language"] == "ar"
    assert body["sources"][0]["path"] == "data/knowledge/ar/store_information.md"
    assert "ألمانيا" in body["answer"]


@pytest.mark.parametrize(
    ("question", "section"),
    [
        ("订单还没发货，能修改收货地址吗？", "修改收货地址"),
        ("可以配送到德国吗？", "可配送地区"),
    ],
)
def test_chat_prefers_specific_knowledge_over_generic_shipping_keywords(
    question: str,
    section: str,
) -> None:
    """地址和配送地区问题不应被“发货/配送”这类泛 FAQ 关键词截获。"""

    response = client.post("/api/chat", json={"question": question})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "knowledge"
    assert body["sources"] == [
        {
            "title": "示例店铺服务资料",
            "section": section,
            "path": "data/knowledge/store_information.md",
        }
    ]


def test_chat_refuses_to_guess_without_creating_a_handoff_when_no_knowledge_matches() -> None:
    """没有检索结果时明确拒答，人工会话只能由顾客主动创建。"""

    response = client.post("/api/chat", json={"question": "你们有线下门店吗？"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "fallback"
    assert body["sources"] == []
    assert body["tool_calls"] == ["safe_refusal"]
    assert "当前知识库中没有找到可确认的资料" in body["answer"]
    assert body["performance"]["model_call_count"] == 0


def test_chat_rejects_a_false_lexical_match_instead_of_citing_an_unrelated_document() -> None:
    """常见英文词不能让“月亮笑话”错误命中物流资料。"""

    response = client.post("/api/chat", json={"question": "Tell me a joke about the moon"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "fallback"
    assert body["sources"] == []
    assert body["tool_calls"] == ["safe_refusal"]
    assert body["performance"]["model_call_count"] == 0


@pytest.mark.parametrize(
    "question",
    [
        "手机保质期多久？",
        "手机保修多久？",
        "How long is the phone warranty?",
    ],
)
def test_chat_never_routes_a_product_warranty_question_to_shipping(question: str) -> None:
    response = client.post("/api/chat", json={"question": question})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "fallback"
    assert body["tool_calls"] == ["safe_refusal"]
    assert body["sources"] == []
    assert "5–10" not in body["answer"]
    assert body["performance"]["model_call_count"] == 0


def test_chat_keeps_a_chinese_unknown_product_response_in_chinese() -> None:
    response = client.post("/api/chat", json={"question": "手机保质期多久？"})

    body = response.json()
    assert body["language"] == "zh"
    assert "当前知识库中没有找到" in body["answer"]


def test_chat_answers_a_verified_electronics_question_with_an_official_source_link() -> None:
    response = client.post("/api/chat", json={"question": "What is the iPhone 16 display size?"})

    body = response.json()
    assert body["category"] == "knowledge"
    assert "6.1-inch" in body["answer"]
    assert body["sources"][0]["path"] == "data/knowledge/en/electronics_catalog_en.md"
    assert body["sources"][0]["source_url"] == "https://www.apple.com/iphone-16/specs/"
    assert body["performance"]["model_call_count"] == 0


def test_chat_does_not_turn_a_model_specification_into_a_warranty_promise() -> None:
    response = client.post("/api/chat", json={"question": "How long is the iPhone 16 warranty?"})

    body = response.json()
    assert body["category"] == "fallback"
    assert body["sources"] == []
    assert body["tool_calls"] == ["safe_refusal"]


@pytest.mark.parametrize(
    "question",
    [
        "欧盟线上购买是否有 14 天撤回权？",
        "What is my EU 14-day withdrawal right?",
        "هل يحق لي الإرجاع خلال سبعة أيام في السعودية؟",
    ],
)
def test_chat_routes_unscoped_regulatory_questions_to_human_compliance(question: str) -> None:
    response = client.post("/api/chat", json={"question": question})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "fallback"
    assert body["sources"] == []
    assert body["tool_calls"] == ["safe_refusal"]
    assert body["performance"]["model_call_count"] == 0

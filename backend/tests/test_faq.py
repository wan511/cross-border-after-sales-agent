"""固定 FAQ 接口的自动化测试。"""

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app


client = TestClient(app)


@pytest.mark.parametrize(
    ("question", "category", "language", "answer_fragment"),
    [
        ("配送需要多久？", "shipping", "zh", "5–10 个工作日"),
        ("How much is the shipping fee?", "shipping_fee", "en", "$59"),
        ("What is your return policy?", "returns", "en", "30 days"),
    ],
)
def test_faq_returns_the_matching_fixed_answer(
    question: str,
    category: str,
    language: str,
    answer_fragment: str,
) -> None:
    """三类已知问题应匹配到正确的固定 FAQ。"""

    response = client.post("/api/faq", json={"question": question})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == category
    assert body["language"] == language
    assert answer_fragment in body["answer"]


def test_faq_returns_a_safe_fallback_for_an_unknown_question() -> None:
    """资料范围外的问题必须明确说明限制，而不是猜测回答。"""

    response = client.post("/api/faq", json={"question": "你们的产品是什么材质？"})

    assert response.status_code == 200
    assert response.json()["category"] == "fallback"
    assert "只能回答配送、运费和退货政策" in response.json()["answer"]


def test_faq_rejects_a_blank_question() -> None:
    """空白内容不应进入 FAQ 匹配逻辑。"""

    response = client.post("/api/faq", json={"question": "   "})

    assert response.status_code == 422

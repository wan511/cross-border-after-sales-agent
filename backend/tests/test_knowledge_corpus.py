"""扩大后的三语运营知识库回归测试。"""

from __future__ import annotations

from collections import Counter

import pytest

from backend.app.knowledge import load_knowledge_chunks, search_knowledge


def test_expanded_knowledge_corpus_has_broad_multilingual_coverage() -> None:
    counts = Counter(chunk.language for chunk in load_knowledge_chunks())

    assert counts["zh"] >= 30
    assert counts["en"] >= 30
    assert counts["ar"] >= 30


@pytest.mark.parametrize(
    ("question", "language", "expected_path", "expected_source_url"),
    [
        (
            "EU 14-day withdrawal right",
            "en",
            "data/knowledge/en/eu_returns_withdrawal_en.md",
            "https://europa.eu/youreurope/citizens/consumers/shopping/shopping-consumer-rights/index_en.htm",
        ),
        (
            "minimum EU legal guarantee for goods",
            "en",
            "data/knowledge/en/eu_legal_guarantee_en.md",
            "https://europa.eu/youreurope/citizens/consumers/shopping/guarantees/index_en.htm",
        ),
        (
            "GDPR right of access personal data",
            "en",
            "data/knowledge/en/gdpr_data_requests_en.md",
            "https://commission.europa.eu/law/law-topic/data-protection/information-individuals_en",
        ),
        (
            "Saudi e-commerce seven-day return",
            "en",
            "data/knowledge/en/saudi_ecommerce_en.md",
            "https://mc.gov.sa/ar/mediacenter/News/Pages/09-07-19-02.aspx",
        ),
    ],
)
def test_regulatory_documents_are_retrievable_with_their_official_source(
    question: str, language: str, expected_path: str, expected_source_url: str
) -> None:
    matches = search_knowledge(question, language=language)  # type: ignore[arg-type]

    assert matches
    assert matches[0].chunk.path == expected_path
    assert matches[0].chunk.source_url == expected_source_url


@pytest.mark.parametrize(
    ("question", "language", "expected_section", "expected_source_url"),
    [
        (
            "iPhone 16 的屏幕尺寸是多少？",
            "zh",
            "Apple iPhone 16",
            "https://www.apple.com/iphone-16/specs/",
        ),
        (
            "What chip is in the MacBook Air M4 2025?",
            "en",
            "Apple MacBook Air 13-inch (M4, 2025)",
            "https://support.apple.com/en-gb/122209",
        ),
        (
            "ما مقاس شاشة iPhone 16؟",
            "ar",
            "Apple iPhone 16",
            "https://www.apple.com/iphone-16/specs/",
        ),
    ],
)
def test_verified_electronics_catalog_retrieves_the_matching_model_and_source(
    question: str, language: str, expected_section: str, expected_source_url: str
) -> None:
    matches = search_knowledge(question, language=language)  # type: ignore[arg-type]

    assert matches
    assert matches[0].chunk.path == f"data/knowledge/{language}/electronics_catalog_{language}.md"
    assert matches[0].chunk.section == expected_section
    assert matches[0].chunk.source_url == expected_source_url


@pytest.mark.parametrize(
    ("question", "language", "expected_path"),
    [
        ("关税和进口税由谁承担？", "zh", "data/knowledge/zh/shipping_logistics.md"),
        ("优惠码可以和其他促销叠加吗？", "zh", "data/knowledge/zh/orders_payments.md"),
        ("保温杯可以放进微波炉吗？", "zh", "data/knowledge/zh/product_guides.md"),
        ("忘记密码如何重置？", "zh", "data/knowledge/zh/account_service.md"),
        ("退货商品需要满足什么条件？", "zh", "data/knowledge/zh/returns_warranty.md"),
        ("Who pays customs duties and import taxes?", "en", "data/knowledge/en/shipping_logistics.md"),
        ("Can a coupon be combined with another promotion?", "en", "data/knowledge/en/orders_payments.md"),
        ("Can I put the tumbler in a microwave?", "en", "data/knowledge/en/product_guides.md"),
        ("How do I reset a forgotten password?", "en", "data/knowledge/en/account_service.md"),
        ("What items are eligible for a return?", "en", "data/knowledge/en/returns_warranty.md"),
        ("من يدفع الرسوم الجمركية؟", "ar", "data/knowledge/ar/shipping_logistics.md"),
        ("هل يمكن جمع رمز الخصم مع عرض آخر؟", "ar", "data/knowledge/ar/orders_payments.md"),
        ("هل يمكن وضع الكوب في الميكروويف؟", "ar", "data/knowledge/ar/product_guides.md"),
        ("نسيت كلمة المرور", "ar", "data/knowledge/ar/account_service.md"),
        ("ما مدة الضمان المحدود؟", "ar", "data/knowledge/ar/returns_warranty.md"),
    ],
)
def test_expanded_knowledge_topics_retrieve_the_expected_document(
    question: str, language: str, expected_path: str
) -> None:
    matches = search_knowledge(question, language=language)  # type: ignore[arg-type]

    assert matches
    assert matches[0].chunk.path == expected_path

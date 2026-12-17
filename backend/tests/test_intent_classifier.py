"""Intent classification may route chat, but cannot bypass server-side guards."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fastapi.testclient import TestClient

import backend.app.main as main
from backend.app.agent import CustomerServiceAgent
from backend.app.intent_classifier import (
    IntentClassificationError,
    IntentClassifier,
    IntentDecision,
    build_intent_classifier,
)
from backend.app.performance import ChatPerformance
from backend.app.state import MemoryStateStore


class FakeClassifier:
    def __init__(self, intent: str, confidence: float = 0.95) -> None:
        self.decision = IntentDecision(intent=intent, confidence=confidence)
        self.questions: list[str] = []

    def classify(self, question: str) -> IntentDecision:
        self.questions.append(question)
        return self.decision


class FakeClient:
    def __init__(self, message: dict[str, Any]) -> None:
        self.message = message
        self.messages: list[dict[str, str]] = []

    def complete_messages(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        self.messages = messages
        return self.message

    @staticmethod
    def message_content(message: dict[str, Any]) -> str:
        return message["content"]


def test_classifier_accepts_only_a_valid_structured_intent() -> None:
    client = FakeClient({"content": '{"intent":"logistics_lookup","confidence":0.94}'})
    decision = IntentClassifier(client).classify("My parcel has not moved")

    assert decision.intent == "logistics_lookup"
    assert client.messages[0]["role"] == "system"
    assert client.messages[1] == {"role": "user", "content": "My parcel has not moved"}

    for content in (
        '{"intent":"refund","confidence":1}',
        '{"intent":"return_request","confidence":1,"tool":"create_ticket"}',
        '{"intent":"return_request","confidence":2}',
        '{"intent":"return_request","confidence":"0.95"}',
        "```json\n{}\n```",
    ):
        with pytest.raises(IntentClassificationError):
            IntentClassifier(FakeClient({"content": content})).classify("question")
    with pytest.raises(IntentClassificationError):
        IntentClassifier(FakeClient({"content": "{}", "tool_calls": [{"name": "order_lookup"}]})).classify("question")


def test_classifier_prevents_negated_or_uncertain_intents_from_starting_a_return() -> None:
    state = MemoryStateStore()
    classifier = FakeClassifier("unknown")
    agent = CustomerServiceAgent(state_store=state, intent_classifier=classifier)

    assert agent.handle_high_confidence("不想退货", "zh", "negated") is None
    assert state.get("negated") is None
    classifier.decision = IntentDecision(intent="return_request", confidence=0.4)
    assert agent.handle_high_confidence("好像要退", "zh", "uncertain") is None
    assert state.get("uncertain") is None


def test_classified_return_uses_the_existing_multi_turn_state_machine() -> None:
    classifier = FakeClassifier("return_request")
    state = MemoryStateStore()
    agent = CustomerServiceAgent(state_store=state, intent_classifier=classifier)

    requested = agent.handle_high_confidence("这件商品我想寄回去", "zh", "classified-return")
    order = agent.handle_high_confidence("ORD-100001", "zh", "classified-return")
    completed = agent.handle_high_confidence("尺寸不合适", "zh", "classified-return")

    assert requested is not None and requested.session_state == "awaiting_return_order_number"
    assert order is not None and order.session_state == "awaiting_return_reason"
    assert completed is not None and "RET-" in completed.answer
    assert state.get("classified-return") is None
    assert len(classifier.questions) == 1


def test_model_intent_routes_to_existing_flow_without_sending_order_number() -> None:
    classifier = FakeClassifier("logistics_lookup")
    performance = ChatPerformance()
    agent = CustomerServiceAgent(intent_classifier=classifier)

    action = agent.handle_high_confidence("包裹一直没送到，订单 ORD-100001", "zh", "logistics", performance)

    assert action is not None
    assert action.category == "logistics_lookup"
    assert "ORD-100001" not in classifier.questions[0]
    assert "[REDACTED_ORDER]" in classifier.questions[0]
    assert performance.model_call_count == 1

    classifier.questions.clear()
    agent.handle_high_confidence("查看 ORD-ABC123 的进度", "zh", "invalid-order")
    assert "ORD-ABC123" not in classifier.questions[0]

    classifier.questions.clear()
    direct_order = agent.handle_high_confidence("ORD-100001", "zh", "direct-order")
    assert direct_order is not None
    assert direct_order.category == "order_lookup"
    assert classifier.questions == []


def test_classifier_inferred_complaint_requires_confirmation() -> None:
    state = MemoryStateStore()
    agent = CustomerServiceAgent(state_store=state, intent_classifier=FakeClassifier("complaint"))

    first = agent.handle_high_confidence("商家处理得很糟，我要正式反馈", "zh", "complaint-flow")
    assert first is not None
    assert first.session_state == "awaiting_confirmation"
    assert "CMP-" not in first.answer

    confirmed = agent.handle_high_confidence("确认投诉", "zh", "complaint-flow")
    assert confirmed is not None
    assert confirmed.category == "complaint_ticket"
    assert "CMP-" in confirmed.answer
    assert state.get("complaint-flow") is None


def test_classifier_inferred_complaint_can_be_cancelled_without_a_ticket() -> None:
    state = MemoryStateStore()
    agent = CustomerServiceAgent(state_store=state, intent_classifier=FakeClassifier("complaint"))

    agent.handle_high_confidence("我要反馈一次糟糕的服务", "zh", "cancel-complaint")
    cancelled = agent.handle_high_confidence("取消", "zh", "cancel-complaint")

    assert cancelled is not None
    assert "CMP-" not in cancelled.answer
    assert state.get("cancel-complaint") is None


def test_safety_rules_run_before_classifier_and_provider_failure_uses_existing_rules() -> None:
    classifier = FakeClassifier("order_lookup")
    agent = CustomerServiceAgent(intent_classifier=classifier)
    safety_action = agent.handle_high_confidence("我要退款", "zh", "safety")

    assert safety_action is not None
    assert safety_action.tool_calls == ["safe_refusal"]
    assert classifier.questions == []

    class FailingClassifier:
        def classify(self, _question: str) -> IntentDecision:
            raise IntentClassificationError("unavailable")

    fallback = CustomerServiceAgent(intent_classifier=FailingClassifier()).handle_high_confidence("我要退货", "zh", "fallback")
    assert fallback is not None
    assert fallback.session_state == "awaiting_return_order_number"


def test_chat_api_uses_injected_classifier_and_reports_its_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "agent", CustomerServiceAgent(intent_classifier=FakeClassifier("logistics_lookup")))

    response = TestClient(main.app).post(
        "/api/chat",
        json={"question": "包裹一直没送到", "session_id": "classified-chat"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "logistics_lookup"
    assert body["session_state"] == "awaiting_logistics_order_number"
    assert body["performance"]["model_call_count"] == 1


def test_knowledge_answer_still_comes_from_cited_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "agent", CustomerServiceAgent(intent_classifier=FakeClassifier("knowledge_question")))

    response = TestClient(main.app).post("/api/chat", json={"question": "配送需要多久？"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "knowledge"
    assert body["sources"]
    assert body["performance"]["model_call_count"] == 1


def test_classifier_requires_an_explicit_key_when_enabled() -> None:
    settings = replace(main.settings, intent_classifier_enabled=True, kimi_api_key=None)
    with pytest.raises(ValueError, match="KIMI_API_KEY"):
        build_intent_classifier(settings)

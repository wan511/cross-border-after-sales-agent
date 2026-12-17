"""Kimi K2.6 适配器、路由边界和故障回退的回归测试。"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

import backend.app.main as main
from backend.app.agent import CustomerServiceAgent
from backend.app.kimi import KIMI_SYSTEM_PROMPT, KimiClient, KimiInvocationError
from backend.app.orchestrator import KimiFunctionCallingOrchestrator
from backend.app.performance import ChatPerformance
from backend.app.settings import Settings


class FakeResponse:
    """仅实现适配器读取的 HTTP 响应接口，避免测试访问真实 Kimi 服务。"""

    def __init__(self, status_code: int, body: Any) -> None:
        self.status_code = status_code
        self._body = body

    def json(self) -> Any:
        return self._body


def test_kimi_client_sends_the_expected_server_side_request() -> None:
    captured: dict[str, Any] = {}

    def sender(url: str, **kwargs: Any) -> FakeResponse:
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse(
            200,
            {"choices": [{"message": {"content": "Kimi 的模拟回答"}}]},
        )

    client = KimiClient(
        api_key="test-kimi-key",
        base_url="https://api.moonshot.cn/v1/",
        request_sender=sender,
    )

    assert client("你们有线下门店吗？") == "Kimi 的模拟回答"
    assert captured["url"] == "https://api.moonshot.cn/v1/chat/completions"
    assert captured["headers"] == {
        "Authorization": "Bearer test-kimi-key",
        "Content-Type": "application/json",
    }
    assert captured["timeout"] == 20
    assert captured["json"]["model"] == "kimi-k2.6"
    assert captured["json"]["max_completion_tokens"] == 512
    assert captured["json"]["thinking"] == {"type": "disabled"}
    assert "max_tokens" not in captured["json"]
    assert captured["json"]["messages"] == [
        {"role": "system", "content": KIMI_SYSTEM_PROMPT},
        {"role": "user", "content": "你们有线下门店吗？"},
    ]


@pytest.mark.parametrize(
    "sender",
    [
        lambda *_args, **_kwargs: FakeResponse(503, {}),
        lambda *_args, **_kwargs: (_ for _ in ()).throw(httpx.TimeoutException("timeout")),
        lambda *_args, **_kwargs: FakeResponse(200, {"choices": []}),
    ],
)
def test_kimi_client_hides_provider_errors(sender: Any) -> None:
    client = KimiClient(
        api_key="test-kimi-key",
        base_url="https://api.moonshot.cn/v1",
        request_sender=sender,
    )

    with pytest.raises(KimiInvocationError):
        client("测试问题")


def test_knowledge_miss_never_uses_kimi_to_guess_an_answer() -> None:
    received_questions: list[str] = []

    def fake_kimi(question: str) -> str:
        received_questions.append(question)
        return "这是 Kimi 的模拟回答。"

    agent = CustomerServiceAgent(llm_client=fake_kimi)
    performance = ChatPerformance()

    order_action = agent.handle_high_confidence("ORD-100001", "zh", "kimi-routing", performance)
    knowledge_miss_action = agent.handle_knowledge_miss("zh", performance)

    assert order_action is not None
    assert order_action.category == "order_lookup"
    assert knowledge_miss_action.category == "fallback"
    assert knowledge_miss_action.tool_calls == ["safe_refusal"]
    assert received_questions == []
    assert performance.model_call_count == 0


def test_question_containing_an_order_number_is_never_sent_to_kimi() -> None:
    received_questions: list[str] = []
    agent = CustomerServiceAgent(
        llm_client=lambda question: received_questions.append(question) or "不应调用"
    )

    action = agent.handle_high_confidence(
        "请告诉我 ORD-100001 的最新情况", "zh", "kimi-order-boundary"
    )

    assert action is not None
    assert action.category == "order_lookup"
    assert received_questions == []


def test_chat_api_refuses_an_ambiguous_question_without_a_kimi_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main,
        "agent",
        CustomerServiceAgent(llm_client=lambda _question: "这是 Kimi 的模拟回答。"),
    )
    client = TestClient(main.app)

    response = client.post("/api/chat", json={"question": "你们有线下门店吗？"})

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "fallback"
    assert "当前知识库中没有找到可确认的资料" in body["answer"]
    assert body["performance"]["model_call_count"] == 0
    assert body["performance"]["model_generation_ms"] == 0


def test_kimi_client_is_not_created_without_a_server_key() -> None:
    settings = Settings(
        environment="test",
        api_auth_token=None,
        admin_password_hash=None,
        admin_session_secret=None,
        allowed_origins=("http://127.0.0.1:5173",),
        api_rate_limit_per_minute=60,
        admin_login_rate_limit_per_minute=5,
        admin_session_ttl_seconds=3_600,
    )

    assert main.create_llm_client(settings) is None


def test_kimi_function_calling_can_only_use_the_read_only_knowledge_tool() -> None:
    requests: list[dict[str, Any]] = []
    responses = [
        FakeResponse(
            200,
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "call-knowledge-1",
                                    "type": "function",
                                    "function": {
                                        "name": "knowledge_search",
                                        "arguments": '{"query":"Do you ship to Germany?"}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
        ),
        FakeResponse(200, {"choices": [{"message": {"role": "assistant", "content": "Yes."}}]}),
    ]

    def sender(_url: str, **kwargs: Any) -> FakeResponse:
        requests.append(kwargs["json"])
        return responses.pop(0)

    answer = KimiFunctionCallingOrchestrator(
        KimiClient(api_key="test-kimi-key", base_url="https://api.moonshot.cn/v1", request_sender=sender)
    )("Do you ship to Germany?")

    assert answer == "Yes."
    assert requests[0]["tools"][0]["function"]["name"] == "knowledge_search"
    assert "order_lookup" not in str(requests[0]["tools"])
    assert requests[1]["messages"][-1]["role"] == "tool"
    assert "Germany" in requests[1]["messages"][-1]["content"]


def test_kimi_function_calling_rejects_a_business_tool_requested_by_the_model() -> None:
    def sender(_url: str, **_kwargs: Any) -> FakeResponse:
        return FakeResponse(
            200,
            {
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {
                                    "id": "call-order-1",
                                    "type": "function",
                                    "function": {
                                        "name": "order_lookup",
                                        "arguments": '{"order_number":"ORD-100001"}',
                                    },
                                }
                            ]
                        }
                    }
                ]
            },
        )

    orchestrator = KimiFunctionCallingOrchestrator(
        KimiClient(api_key="test-kimi-key", base_url="https://api.moonshot.cn/v1", request_sender=sender)
    )

    with pytest.raises(KimiInvocationError):
        orchestrator("Where is my order?")

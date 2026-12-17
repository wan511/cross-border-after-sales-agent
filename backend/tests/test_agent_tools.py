"""规则 Agent 的工具层与高确定性流程测试。"""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.app.agent import (
    BaseTool,
    CustomerServiceAgent,
    DuplicateToolCallError,
    ToolExecutionError,
    ToolParameterError,
    ToolRunner,
    ToolTimeoutError,
)
from backend.app.main import app


class EchoTool(BaseTool):
    name = "echo"
    required_parameters = ("value",)

    def execute(self, *, value: str) -> dict[str, Any]:
        return {"value": value}


class FailingTool(BaseTool):
    name = "failing"

    def execute(self) -> dict[str, Any]:
        raise RuntimeError("simulated dependency failure")


class SlowTool(BaseTool):
    name = "slow"
    timeout_ms = 1

    def execute(self) -> dict[str, Any]:
        time.sleep(0.03)
        return {"completed": True}


def test_tool_runner_wraps_a_tool_failure() -> None:
    """依赖异常不能伪装成成功的工具结果。"""

    with pytest.raises(ToolExecutionError, match="failing"):
        ToolRunner().call(FailingTool(), {})


def test_tool_runner_enforces_a_tool_timeout() -> None:
    """慢工具必须在自己的超时上限后失败，而不是阻塞聊天接口。"""

    with pytest.raises(ToolTimeoutError, match="slow"):
        ToolRunner().call(SlowTool(), {})


def test_tool_runner_rejects_a_duplicate_call_in_one_turn() -> None:
    """同一轮中相同工具和相同参数只允许执行一次。"""

    runner = ToolRunner()
    tool = EchoTool()

    assert runner.call(tool, {"value": "same input"}) == {"value": "same input"}
    with pytest.raises(DuplicateToolCallError, match="echo"):
        runner.call(tool, {"value": "same input"})


def test_tool_runner_allows_independent_parallel_calls_but_still_rejects_duplicates() -> None:
    runner = ToolRunner()
    tool = EchoTool()

    results = runner.call_parallel(
        [(tool, {"value": "first"}), (tool, {"value": "second"})]
    )

    assert results == [{"value": "first"}, {"value": "second"}]
    with pytest.raises(DuplicateToolCallError, match="echo"):
        runner.call_parallel([(tool, {"value": "same"}), (tool, {"value": "same"})])


def test_tool_runner_rejects_missing_required_parameter() -> None:
    """工具执行前要先验证必填参数。"""

    with pytest.raises(ToolParameterError, match="value"):
        ToolRunner().call(EchoTool(), {})


def test_agent_uses_order_tool_for_a_direct_order_number() -> None:
    """仅输入规范订单号是确定性订单查询，不能进入模型路径。"""

    action = CustomerServiceAgent().handle_high_confidence("ORD-100001", "zh", "order-session")

    assert action is not None
    assert action.category == "order_lookup"
    assert action.tool_calls == ["order_lookup"]
    assert "ORD-100001" in action.answer


def test_agent_uses_the_dedicated_logistics_tool_when_logistics_intent_and_order_are_present() -> None:
    """物流意图不能只显示为普通查单，前端工具轨迹应可区分该业务路径。"""

    action = CustomerServiceAgent().handle_high_confidence(
        "请查询 ORD-100001 的物流", "zh", "logistics-direct-session"
    )

    assert action is not None
    assert action.category == "logistics_lookup"
    assert action.tool_calls == ["logistics_lookup"]
    assert "DHL" in action.answer
    assert "DHL-TEST-100001" in action.answer


def test_agent_collects_an_order_number_before_running_logistics_lookup() -> None:
    """物流查询同样需要订单号，并且只在同一会话的下一轮消费该状态。"""

    agent = CustomerServiceAgent()
    requested = agent.handle_high_confidence("帮我查物流", "zh", "logistics-state-session")
    completed = agent.handle_high_confidence("ORD-100003", "zh", "logistics-state-session")

    assert requested is not None
    assert requested.category == "logistics_lookup"
    assert requested.session_state == "awaiting_logistics_order_number"
    assert completed is not None
    assert completed.category == "logistics_lookup"
    assert completed.tool_calls == ["logistics_lookup"]
    assert completed.session_state is None
    assert "FedEx" in completed.answer


def test_agent_collects_then_uses_order_number_for_a_return() -> None:
    """退货意图先进入会话状态，再只接受订单号完成下一步。"""

    agent = CustomerServiceAgent()
    requested = agent.handle_high_confidence("我要退货", "zh", "return-session")
    order_collected = agent.handle_high_confidence("ORD-100001", "zh", "return-session")
    completed = agent.handle_high_confidence("商品尺寸不合适", "zh", "return-session")

    assert requested is not None
    assert requested.category == "return_order_collection"
    assert requested.session_state == "awaiting_return_order_number"
    assert requested.tool_calls == ["return_order_collection"]
    assert order_collected is not None
    assert order_collected.session_state == "awaiting_return_reason"
    assert order_collected.tool_calls == ["order_lookup", "return_order_collection"]
    assert completed is not None
    assert completed.category == "return_order_collection"
    assert completed.session_state is None
    assert completed.tool_calls == ["return_order_collection"]
    assert "ORD-100001" in completed.answer


def test_agent_handles_a_return_with_an_order_number_in_one_message() -> None:
    """已随退货意图提供订单号时，同样不能漏掉订单核验。"""

    action = CustomerServiceAgent().handle_high_confidence(
        "我要退货，订单号 ORD-100001",
        "zh",
        "combined-return-session",
    )

    assert action is not None
    assert action.category == "return_order_collection"
    assert action.tool_calls == ["order_lookup", "return_order_collection"]
    assert action.session_state == "awaiting_return_reason"
    assert "退换货原因" in action.answer


def test_agent_creates_complaint_ticket_without_using_the_model() -> None:
    """明确投诉直接建本地投诉单。"""

    action = CustomerServiceAgent().handle_high_confidence("我要投诉商品破损", "zh", "complaint-session")

    assert action is not None
    assert action.category == "complaint_ticket"
    assert action.tool_calls == ["complaint_ticket_creation"]
    assert "CMP-" in action.answer


def test_agent_returns_a_safe_refusal_when_a_deterministic_tool_fails() -> None:
    """工具故障时不能编造结果，也不能自动创建人工会话。"""

    agent = CustomerServiceAgent()
    agent._complaint_ticket_tool = FailingTool()

    action = agent.handle_high_confidence("我要投诉商品破损", "zh", "failed-tool-session")

    assert action is not None
    assert action.category == "fallback"
    assert action.tool_calls == ["safe_refusal"]


@pytest.mark.parametrize("question", ["我要退款", "请赔偿我的损失", "我的银行卡号是 4111111111111111"])
def test_agent_safely_refuses_payment_or_sensitive_requests_without_model(question: str) -> None:
    """退款、赔偿和敏感信息不调用模型，也不自动创建人工会话。"""

    action = CustomerServiceAgent().handle_high_confidence(question, "zh", "safety-session")

    assert action is not None
    assert action.category == "fallback"
    assert action.tool_calls == ["safe_refusal"]


def test_chat_api_keeps_return_state_between_browser_messages() -> None:
    """浏览器带同一 session_id 时，状态机可跨两次聊天请求工作。"""

    client = TestClient(app)
    first = client.post(
        "/api/chat",
        json={"question": "我要退货", "session_id": "browser-return-flow"},
    )
    second = client.post(
        "/api/chat",
        json={"question": "ORD-100001", "session_id": "browser-return-flow"},
    )
    third = client.post(
        "/api/chat",
        json={"question": "商品破损", "session_id": "browser-return-flow"},
    )

    assert first.status_code == 200
    assert first.json()["session_state"] == "awaiting_return_order_number"
    assert first.json()["tool_calls"] == ["return_order_collection"]
    assert second.status_code == 200
    assert second.json()["category"] == "return_order_collection"
    assert second.json()["tool_calls"] == ["order_lookup", "return_order_collection"]
    assert second.json()["session_state"] == "awaiting_return_reason"
    assert third.status_code == 200
    assert third.json()["session_state"] is None
    assert third.json()["tool_calls"] == ["return_order_collection"]

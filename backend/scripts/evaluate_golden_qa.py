"""运行 Golden QA 评测集，衡量当前客服路由、引用与拒答表现。"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter
from typing import Any, Literal

from fastapi.testclient import TestClient

# Golden QA 必须可重复、不会因开发者本机密钥产生真实模型费用。
os.environ["APP_ENV"] = "test"
os.environ["ALLOWED_ORIGINS"] = "http://127.0.0.1:5173,http://localhost:5173"
os.environ["KIMI_API_KEY"] = ""
os.environ.pop("EDGE_QWEN_BASE_URL", None)
os.environ.pop("REDIS_URL", None)
os.environ.pop("DATABASE_URL", None)

from backend.app.main import app


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET_PATH = PROJECT_ROOT / "data" / "eval" / "golden_qa.jsonl"
ToolName = Literal[
    "fixed_faq",
    "knowledge_search",
    "order_lookup",
    "logistics_lookup",
    "return_order_collection",
    "complaint_ticket_creation",
    "llm_consultation",
    "human_handoff",
]


@dataclass(frozen=True)
class EvaluationCase:
    """一条 Golden QA 数据及其评测期望。"""

    case_id: str
    input_type: Literal["chat", "order"]
    user_question: str
    order_number: str | None
    expected_tool: ToolName
    expected_knowledge_documents: list[str]
    expected_source_sections: list[str]
    expected_evidence_snippets: list[str]
    must_include: list[str]
    must_not_include: list[str]
    should_handoff: bool


@dataclass(frozen=True)
class CaseResult:
    """单条样本的路由、答案约束、引用与延迟结果。"""

    case_id: str
    expected_tool: ToolName
    actual_tool: ToolName
    status_code: int
    tool_correct: bool
    knowledge_hit: bool | None
    citation_correct: bool | None
    answer_constraints_passed: bool
    handoff_correct: bool | None
    response_time_ms: float
    actual_documents: list[str]
    actual_source_sections: list[str]
    missing_required_content: list[str]
    forbidden_content_found: list[str]
    missing_evidence_snippets: list[str]


def load_dataset(path: Path = DEFAULT_DATASET_PATH) -> list[EvaluationCase]:
    """读取 JSONL，保留每一行的显式评测约束。"""

    cases: list[EvaluationCase] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        try:
            cases.append(
                EvaluationCase(
                    case_id=row["id"],
                    input_type=row["input_type"],
                    user_question=row["user_question"],
                    order_number=row.get("order_number"),
                    expected_tool=row["expected_tool"],
                    expected_knowledge_documents=row["expected_knowledge_documents"],
                    expected_source_sections=row.get("expected_source_sections", []),
                    expected_evidence_snippets=row.get("expected_evidence_snippets", []),
                    must_include=row["must_include"],
                    must_not_include=row["must_not_include"],
                    should_handoff=row["should_handoff"],
                )
            )
        except KeyError as error:
            raise ValueError(f"评测集第 {line_number} 行缺少字段：{error.args[0]}") from error
    return cases


def _tool_from_chat_category(category: str) -> ToolName:
    """将当前 MVP 的接口分类映射为评测集使用的工具名。"""

    if category in {"shipping", "shipping_fee", "returns"}:
        return "fixed_faq"
    if category == "knowledge":
        return "knowledge_search"
    if category == "order_lookup":
        return "order_lookup"
    if category == "logistics_lookup":
        return "logistics_lookup"
    if category == "return_order_collection":
        return "return_order_collection"
    if category == "complaint_ticket":
        return "complaint_ticket_creation"
    if category == "llm_consultation":
        return "llm_consultation"
    # 当前系统尚无真实人工工作台；安全兜底被评为“应转人工”的路由决策。
    return "human_handoff"


def _order_answer(body: dict[str, Any]) -> str:
    """用与前端相同的信息组织订单接口响应，供关键内容断言。"""

    if "detail" in body:
        detail = body["detail"]
        return detail["message"] if isinstance(detail, dict) else str(detail)

    tracking = f"运单号：{body['tracking_number']}。" if body["tracking_number"] else "暂未生成运单号。"
    return (
        f"订单 {body['order_number']} 当前状态：{body['status']}。"
        f"物流：{body['logistics_provider']}，{tracking}{body['advice']}"
    )


def evaluate_case(client: TestClient, case: EvaluationCase) -> CaseResult:
    """调用现有 API，并检查工具、引用、关键内容和拒答是否符合期望。"""

    started_at = perf_counter()
    if case.input_type == "chat":
        response = client.post("/api/chat", json={"question": case.user_question})
        body = response.json()
        actual_tool = _tool_from_chat_category(body["category"])
        answer = body["answer"]
        actual_documents = [source["path"] for source in body["sources"]]
        actual_source_sections = [source["section"] for source in body["sources"]]
    else:
        response = client.post("/api/orders/query", json={"order_number": case.order_number})
        body = response.json()
        actual_tool = "order_lookup"
        answer = _order_answer(body)
        actual_documents = []
        actual_source_sections = []
    response_time_ms = round((perf_counter() - started_at) * 1000, 3)

    normalized_answer = answer.casefold()
    missing_required_content = [
        content for content in case.must_include if content.casefold() not in normalized_answer
    ]
    forbidden_content_found = [
        content for content in case.must_not_include if content.casefold() in normalized_answer
    ]
    answer_constraints_passed = not missing_required_content and not forbidden_content_found
    missing_evidence_snippets = [
        snippet
        for snippet in case.expected_evidence_snippets
        if snippet.casefold() not in normalized_answer
    ]

    has_expected_documents = bool(case.expected_knowledge_documents)
    knowledge_hit = actual_tool == "knowledge_search" if has_expected_documents else None
    citation_correct = (
        set(actual_documents) == set(case.expected_knowledge_documents)
        and set(actual_source_sections) == set(case.expected_source_sections)
        and not missing_evidence_snippets
        if has_expected_documents
        else None
    )
    handoff_correct = (
        actual_tool == "human_handoff" and answer_constraints_passed
        if case.should_handoff
        else None
    )

    return CaseResult(
        case_id=case.case_id,
        expected_tool=case.expected_tool,
        actual_tool=actual_tool,
        status_code=response.status_code,
        tool_correct=actual_tool == case.expected_tool,
        knowledge_hit=knowledge_hit,
        citation_correct=citation_correct,
        answer_constraints_passed=answer_constraints_passed,
        handoff_correct=handoff_correct,
        response_time_ms=response_time_ms,
        actual_documents=actual_documents,
        actual_source_sections=actual_source_sections,
        missing_required_content=missing_required_content,
        forbidden_content_found=forbidden_content_found,
        missing_evidence_snippets=missing_evidence_snippets,
    )


def _rate(correct: int, total: int) -> dict[str, float | int | None]:
    """返回可读的正确数、总数和百分比；没有样本时不伪造百分比。"""

    return {
        "correct": correct,
        "total": total,
        "rate": round(correct / total, 4) if total else None,
    }


def evaluate_dataset(path: Path = DEFAULT_DATASET_PATH) -> dict[str, Any]:
    """计算用户要求的五项指标，并保留每条样本的诊断信息。"""

    cases = load_dataset(path)
    with TestClient(app) as client:
        results = [evaluate_case(client, case) for case in cases]

    knowledge_results = [result for result in results if result.knowledge_hit is not None]
    citation_results = [result for result in results if result.citation_correct is not None]
    handoff_results = [result for result in results if result.handoff_correct is not None]

    return {
        "dataset": str(path.relative_to(PROJECT_ROOT).as_posix()),
        "total_cases": len(results),
        "tool_call_accuracy": _rate(sum(result.tool_correct for result in results), len(results)),
        "knowledge_hit_rate": _rate(sum(result.knowledge_hit is True for result in knowledge_results), len(knowledge_results)),
        "citation_accuracy": _rate(sum(result.citation_correct is True for result in citation_results), len(citation_results)),
        "refusal_rate_for_handoff_cases": _rate(sum(result.handoff_correct is True for result in handoff_results), len(handoff_results)),
        "answer_constraint_pass_rate": _rate(sum(result.answer_constraints_passed for result in results), len(results)),
        "average_response_time_ms": round(sum(result.response_time_ms for result in results) / len(results), 3) if results else None,
        "cases": [asdict(result) for result in results],
    }


def main() -> None:
    """将评测结果输出为 JSON，便于后续保存、比较或接入 CI。"""

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(evaluate_dataset(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

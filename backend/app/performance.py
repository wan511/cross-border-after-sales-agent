"""聊天单轮请求的分段性能统计。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ChatPerformance:
    """只保存当前请求的耗时，避免在 MVP 中引入数据库或全局状态。"""

    intent_recognition_ms: float = 0.0
    knowledge_retrieval_ms: float = 0.0
    model_generation_ms: float = 0.0
    tool_call_ms: float = 0.0
    total_ms: float = 0.0
    model_call_count: int = 0
    tool_call_count: int = 0

    def record_tool_call(self, tool_name: str, elapsed_ms: float) -> None:
        """记录工具调用；模型耗时是工具耗时中的一个可单独观察的子集。"""

        self.tool_call_ms += elapsed_ms
        self.tool_call_count += 1
        if tool_name == "llm_consultation":
            self.model_generation_ms += elapsed_ms
            self.model_call_count += 1

    def as_response(self) -> dict[str, float | int]:
        """将内部高精度计时转换为稳定、易阅读的 API 数据。"""

        return {
            "intent_recognition_ms": round(self.intent_recognition_ms, 3),
            "knowledge_retrieval_ms": round(self.knowledge_retrieval_ms, 3),
            "model_generation_ms": round(self.model_generation_ms, 3),
            "tool_call_ms": round(self.tool_call_ms, 3),
            "total_ms": round(self.total_ms, 3),
            "model_call_count": self.model_call_count,
            "tool_call_count": self.tool_call_count,
        }

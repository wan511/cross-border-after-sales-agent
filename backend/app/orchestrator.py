"""Kimi Function Calling 的最小受控编排器。"""

from __future__ import annotations

import json
from typing import Any

from .kimi import KIMI_SYSTEM_PROMPT, KimiClient, KimiInvocationError
from .knowledge import search_knowledge
from .language import detect_language


KNOWLEDGE_SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "knowledge_search",
        "description": "Search the multilingual store knowledge base for factual policy or product information.",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "maxLength": 500}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}


class KimiFunctionCallingOrchestrator:
    """最多执行一次只读知识检索；订单、资金和售后工具不会暴露给模型。"""

    def __init__(self, client: KimiClient) -> None:
        self._client = client

    def __call__(self, question: str) -> str:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": KIMI_SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ]
        first_message = self._client.complete_messages(messages, tools=[KNOWLEDGE_SEARCH_TOOL])
        calls = first_message.get("tool_calls")
        if not calls:
            return self._client.message_content(first_message)
        if not isinstance(calls, list) or len(calls) != 1:
            raise KimiInvocationError("模型请求了不允许的工具调用。")
        call = calls[0]
        try:
            name = call["function"]["name"]
            arguments = json.loads(call["function"]["arguments"])
            query = arguments["query"].strip()
            call_id = call["id"]
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise KimiInvocationError("模型返回了不合法的工具参数。") from error
        if name != "knowledge_search" or not query or len(query) > 500:
            raise KimiInvocationError("模型请求了不允许的工具调用。")
        matches = search_knowledge(query, language=detect_language(question))
        evidence = [
            {"title": match.chunk.title, "section": match.chunk.section, "content": match.chunk.content}
            for match in matches
        ]
        # Keep the provider's tool-call envelope intact.  In particular, do not
        # manufacture an empty ``content`` field: some OpenAI-compatible
        # providers reject an empty assistant message when it only contains a
        # tool call.
        assistant_message: dict[str, Any] = {"role": "assistant", "tool_calls": calls}
        if content := first_message.get("content"):
            assistant_message["content"] = content
        messages.extend([
            assistant_message,
            {"role": "tool", "tool_call_id": call_id, "content": json.dumps(evidence, ensure_ascii=False)},
        ])
        final_message = self._client.complete_messages(messages)
        return self._client.message_content(final_message)

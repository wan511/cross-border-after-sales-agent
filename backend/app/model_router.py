"""分层模型路由：中文模糊咨询优先端侧 Qwen，其他语言使用 Kimi。"""

from __future__ import annotations

from collections.abc import Callable

import httpx

from .kimi import KIMI_SYSTEM_PROMPT, KimiClient, KimiInvocationError
from .language import detect_language
from .orchestrator import KimiFunctionCallingOrchestrator
from .settings import Settings


class ModelUnavailableError(RuntimeError):
    """模型层全部不可用；上层 Agent 应改走人工兜底。"""


class EdgeQwenClient:
    """对接已部署的 Qwen3.5-2B + LoRA OpenAI 兼容推理端点，不携带业务工具。"""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None,
        timeout_seconds: int,
        request_sender: Callable[..., httpx.Response] = httpx.post,
    ) -> None:
        self._endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self._model = model
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._request_sender = request_sender

    def __call__(self, question: str) -> str:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            response = self._request_sender(
                self._endpoint,
                headers=headers,
                json={
                    "model": self._model,
                    "max_tokens": 384,
                    "messages": [
                        {"role": "system", "content": KIMI_SYSTEM_PROMPT},
                        {"role": "user", "content": question},
                    ],
                },
                timeout=self._timeout_seconds,
            )
            if not 200 <= response.status_code < 300:
                raise ModelUnavailableError("端侧模型服务返回失败状态。")
            content = response.json()["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ModelUnavailableError("端侧模型未返回可用文本。")
            return content.strip()[:6_000]
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as error:
            raise ModelUnavailableError("端侧模型暂时不可用。") from error


class LayeredModelRouter:
    """严格按语言选择模型；规则和业务工具已经在调用本类前完成。"""

    def __init__(
        self,
        *,
        edge_client: Callable[[str], str] | None,
        cloud_client: Callable[[str], str] | None,
    ) -> None:
        self._edge_client = edge_client
        self._cloud_client = cloud_client

    def __call__(self, question: str) -> str:
        language = detect_language(question)
        clients = [self._edge_client, self._cloud_client] if language == "zh" else [self._cloud_client]
        errors: list[Exception] = []
        for client in clients:
            if client is None:
                continue
            try:
                return client(question)
            except (ModelUnavailableError, KimiInvocationError) as error:
                errors.append(error)
        raise ModelUnavailableError("没有可用的分层模型服务。") from (errors[-1] if errors else None)


def build_model_router(settings: Settings) -> LayeredModelRouter | None:
    edge_client = (
        EdgeQwenClient(
            base_url=settings.edge_qwen_base_url or "",
            model=settings.edge_qwen_model,
            api_key=settings.edge_qwen_api_key,
            timeout_seconds=settings.edge_qwen_timeout_seconds,
        )
        if settings.edge_qwen_enabled
        else None
    )
    cloud_client = (
        KimiFunctionCallingOrchestrator(KimiClient(
            api_key=settings.kimi_api_key or "",
            base_url=settings.kimi_base_url,
            model=settings.kimi_model,
            timeout_seconds=settings.kimi_timeout_seconds,
            max_output_tokens=settings.kimi_max_output_tokens,
        ))
        if settings.kimi_enabled
        else None
    )
    return LayeredModelRouter(edge_client=edge_client, cloud_client=cloud_client) if edge_client or cloud_client else None

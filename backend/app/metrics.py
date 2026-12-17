"""无额外依赖的 Prometheus 文本指标，便于本地和容器抓取。"""

from __future__ import annotations

from collections import Counter
from threading import Lock

from .performance import ChatPerformance


class PrometheusMetrics:
    def __init__(self) -> None:
        self._lock = Lock()
        self._http_requests: Counter[tuple[str, str]] = Counter()
        self._chat_categories: Counter[str] = Counter()
        self._chat_total_ms_sum = 0.0
        self._chat_total_count = 0
        self._model_calls = 0
        self._tool_calls = 0
        self._handoff_events: Counter[str] = Counter()
        self._account_events: Counter[tuple[str, str]] = Counter()

    def observe_http(self, path: str, status_code: int) -> None:
        if not path.startswith("/api") and path != "/metrics":
            return
        with self._lock:
            self._http_requests[(path, str(status_code))] += 1

    def observe_chat(self, category: str, performance: ChatPerformance) -> None:
        with self._lock:
            self._chat_categories[category] += 1
            self._chat_total_count += 1
            self._chat_total_ms_sum += performance.total_ms
            self._model_calls += performance.model_call_count
            self._tool_calls += performance.tool_call_count

    def observe_handoff(self, event: str) -> None:
        with self._lock:
            self._handoff_events[event] += 1

    def observe_account(self, event: str, role: str) -> None:
        with self._lock:
            self._account_events[(event, role)] += 1

    def render(self) -> str:
        with self._lock:
            lines = [
                "# HELP customer_service_http_requests_total HTTP responses by endpoint and status.",
                "# TYPE customer_service_http_requests_total counter",
            ]
            lines.extend(
                f'customer_service_http_requests_total{{path="{path}",status="{status}"}} {count}'
                for (path, status), count in sorted(self._http_requests.items())
            )
            lines.extend([
                "# HELP customer_service_chat_requests_total Chat responses by route category.",
                "# TYPE customer_service_chat_requests_total counter",
            ])
            lines.extend(
                f'customer_service_chat_requests_total{{category="{category}"}} {count}'
                for category, count in sorted(self._chat_categories.items())
            )
            lines.extend([
                "# HELP customer_service_chat_latency_ms Chat total latency in milliseconds.",
                "# TYPE customer_service_chat_latency_ms summary",
                f"customer_service_chat_latency_ms_sum {self._chat_total_ms_sum:.3f}",
                f"customer_service_chat_latency_ms_count {self._chat_total_count}",
                "# HELP customer_service_model_calls_total Model calls made by the controlled Agent.",
                "# TYPE customer_service_model_calls_total counter",
                f"customer_service_model_calls_total {self._model_calls}",
                "# HELP customer_service_tool_calls_total Business and model tool calls.",
                "# TYPE customer_service_tool_calls_total counter",
                f"customer_service_tool_calls_total {self._tool_calls}",
                "# HELP customer_service_handoff_events_total Human-support lifecycle events.",
                "# TYPE customer_service_handoff_events_total counter",
            ])
            lines.extend(
                f'customer_service_handoff_events_total{{event="{event}"}} {count}'
                for event, count in sorted(self._handoff_events.items())
            )
            lines.extend([
                "# HELP customer_service_account_events_total Account registration and login events by role.",
                "# TYPE customer_service_account_events_total counter",
            ])
            lines.extend(
                f'customer_service_account_events_total{{event="{event}",role="{role}"}} {count}'
                for (event, role), count in sorted(self._account_events.items())
            )
            return "\n".join(lines) + "\n"

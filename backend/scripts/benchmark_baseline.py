"""记录本机进程内 API 性能基线；不依赖数据库、网络或第三方基准工具。"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from statistics import mean, median
from time import perf_counter

from fastapi.testclient import TestClient

# A benchmark must measure the deterministic in-process baseline, not inherit
# a developer's production database, Redis, MFA, or model configuration.
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = ""
os.environ["REDIS_URL"] = ""
os.environ["KIMI_API_KEY"] = ""
os.environ["EDGE_QWEN_BASE_URL"] = ""
os.environ["API_RATE_LIMIT_PER_MINUTE"] = "10000"
os.environ["ADMIN_LOGIN_RATE_LIMIT_PER_MINUTE"] = "100"
os.environ["WEBSOCKET_RATE_LIMIT_PER_MINUTE"] = "10000"

from backend.app.main import app


WARMUP_REQUESTS = 20
MEASURED_REQUESTS = 200


@dataclass(frozen=True)
class Scenario:
    """一类需要测量的 API 请求。"""

    name: str
    path: str
    payload: dict[str, str]
    expected_status: int


@dataclass(frozen=True)
class BenchmarkResult:
    """单类请求的延迟统计，单位均为毫秒。"""

    name: str
    expected_status: int
    samples: int
    min_ms: float
    p50_ms: float
    p95_ms: float
    max_ms: float
    mean_ms: float


SCENARIOS = (
    Scenario("聊天：配送 FAQ", "/api/chat", {"question": "配送需要多久？"}, 200),
    Scenario("聊天：知识库检索", "/api/chat", {"question": "旅行收纳包是什么材质？"}, 200),
    Scenario("聊天：退货 FAQ", "/api/chat", {"question": "退货政策是什么？"}, 200),
    Scenario("订单：正常查询", "/api/orders/query", {"order_number": "ORD-100001"}, 200),
    Scenario("订单：不存在", "/api/orders/query", {"order_number": "ORD-999999"}, 404),
    Scenario("订单：格式错误", "/api/orders/query", {"order_number": "100001"}, 422),
)


def percentile(values: list[float], percentage: float) -> float:
    """用线性插值计算百分位数，避免增加统计依赖。"""

    sorted_values = sorted(values)
    index = (len(sorted_values) - 1) * percentage
    lower_index = int(index)
    upper_index = min(lower_index + 1, len(sorted_values) - 1)
    fraction = index - lower_index
    return sorted_values[lower_index] + (sorted_values[upper_index] - sorted_values[lower_index]) * fraction


def benchmark_scenario(client: TestClient, scenario: Scenario) -> BenchmarkResult:
    """预热后，对同一请求测量多次并验证每次状态码。"""

    for _ in range(WARMUP_REQUESTS):
        assert client.post(scenario.path, json=scenario.payload).status_code == scenario.expected_status

    durations_ms: list[float] = []
    for _ in range(MEASURED_REQUESTS):
        started_at = perf_counter()
        response = client.post(scenario.path, json=scenario.payload)
        durations_ms.append((perf_counter() - started_at) * 1000)
        assert response.status_code == scenario.expected_status

    return BenchmarkResult(
        name=scenario.name,
        expected_status=scenario.expected_status,
        samples=MEASURED_REQUESTS,
        min_ms=round(min(durations_ms), 3),
        p50_ms=round(median(durations_ms), 3),
        p95_ms=round(percentile(durations_ms, 0.95), 3),
        max_ms=round(max(durations_ms), 3),
        mean_ms=round(mean(durations_ms), 3),
    )


def main() -> None:
    """输出可直接复制到基线文档的 JSON 结果。"""

    with TestClient(app) as client:
        results = [asdict(benchmark_scenario(client, scenario)) for scenario in SCENARIOS]

    print(
        json.dumps(
            {
                "measurement": "in-process FastAPI TestClient",
                "warmup_requests_per_scenario": WARMUP_REQUESTS,
                "measured_requests_per_scenario": MEASURED_REQUESTS,
                "results": results,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

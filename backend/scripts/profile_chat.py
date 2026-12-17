"""采样聊天接口的分段性能统计，供优化前后对比。"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from fastapi.testclient import TestClient

from backend.app.main import app


SAMPLE_CASES = (
    ("fixed_faq", "配送需要多久？"),
    ("knowledge", "旅行收纳包是什么材质？"),
    ("order_lookup", "ORD-100001"),
    ("ambiguous_handoff", "你们有线下门店吗？"),
)


def profile_chat(rounds: int = 30) -> dict[str, Any]:
    """对每个固定问题采样多轮，返回服务端分段计时的平均值。"""

    if rounds < 1:
        raise ValueError("rounds 必须至少为 1")

    samples: dict[str, list[dict[str, float | int]]] = defaultdict(list)
    categories: dict[str, str] = {}
    with TestClient(app) as client:
        for case_name, question in SAMPLE_CASES:
            for _ in range(rounds):
                response = client.post("/api/chat", json={"question": question})
                response.raise_for_status()
                body = response.json()
                categories[case_name] = body["category"]
                samples[case_name].append(body["performance"])

    averages = {
        case_name: {
            "category": categories[case_name],
            "rounds": len(case_samples),
            **{
                key: round(sum(float(sample[key]) for sample in case_samples) / len(case_samples), 3)
                for key in case_samples[0]
            },
        }
        for case_name, case_samples in samples.items()
    }
    return {"rounds_per_case": rounds, "averages": averages}


def main() -> None:
    print(json.dumps(profile_chat(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

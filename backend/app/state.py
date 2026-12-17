"""售后有限状态机的存储抽象：开发环境内存，部署时可切换 Redis。"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from threading import Lock
from typing import Any, Protocol


@dataclass(frozen=True)
class AfterSalesState:
    flow: str
    step: str
    order_number: str | None = None
    reason: str | None = None


class StateStore(Protocol):
    def get(self, session_id: str) -> AfterSalesState | None: ...

    def set(self, session_id: str, state: AfterSalesState) -> None: ...

    def delete(self, session_id: str) -> None: ...


class MemoryStateStore:
    """测试和单实例开发使用；进程重启后状态自然失效。"""

    def __init__(self) -> None:
        self._states: dict[str, AfterSalesState] = {}
        self._lock = Lock()

    def get(self, session_id: str) -> AfterSalesState | None:
        with self._lock:
            return self._states.get(session_id)

    def set(self, session_id: str, state: AfterSalesState) -> None:
        with self._lock:
            self._states[session_id] = state

    def delete(self, session_id: str) -> None:
        with self._lock:
            self._states.pop(session_id, None)


class RedisStateStore:
    """Redis 状态存储。依赖延迟导入，未配置 Redis 时不会影响本地启动。"""

    def __init__(self, redis_url: str, ttl_seconds: int = 1_800) -> None:
        self._redis_url = redis_url
        self._ttl_seconds = ttl_seconds
        self._client: Any | None = None

    def _connection(self) -> Any:
        if self._client is None:
            try:
                import redis
            except ImportError as error:  # pragma: no cover - 仅生产部署依赖
                raise RuntimeError("启用 REDIS_URL 时必须安装 redis 依赖。") from error
            self._client = redis.Redis.from_url(self._redis_url, decode_responses=True)
        return self._client

    @staticmethod
    def _key(session_id: str) -> str:
        return f"after-sales:state:{session_id}"

    def get(self, session_id: str) -> AfterSalesState | None:
        import json

        raw = self._connection().get(self._key(session_id))
        return AfterSalesState(**json.loads(raw)) if raw else None

    def set(self, session_id: str, state: AfterSalesState) -> None:
        import json

        self._connection().setex(
            self._key(session_id), self._ttl_seconds, json.dumps(asdict(state), ensure_ascii=False)
        )

    def delete(self, session_id: str) -> None:
        self._connection().delete(self._key(session_id)
        )


def build_state_store(redis_url: str | None, ttl_seconds: int = 1_800) -> StateStore:
    return RedisStateStore(redis_url, ttl_seconds) if redis_url else MemoryStateStore()

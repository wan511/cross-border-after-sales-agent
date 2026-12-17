"""Low-volume handoff change notifications for WebSocket clients.

The HTTP handlers remain the source of truth.  This module only tells clients
*when* to re-read that truth, avoiding a database query per socket every few
seconds.  With Redis configured, notifications are shared by every API
instance; without it, the same interface works for local development.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from threading import Lock
from typing import Any, AsyncIterator


CHANNEL = "customer-service:handoff-events"


@dataclass(frozen=True)
class HandoffEvent:
    ticket_id: str
    merchant_username: str
    customer_username: str

    def as_dict(self) -> dict[str, str]:
        return {
            "ticket_id": self.ticket_id,
            "merchant_username": self.merchant_username,
            "customer_username": self.customer_username,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "HandoffEvent | None":
        values = (payload.get("ticket_id"), payload.get("merchant_username"), payload.get("customer_username"))
        if not all(isinstance(value, str) and value for value in values):
            return None
        return cls(*values)


@dataclass(frozen=True)
class _Subscriber:
    loop: asyncio.AbstractEventLoop
    queue: asyncio.Queue[HandoffEvent]


class HandoffEventBus:
    """Fan out handoff updates locally or through Redis without polling the DB."""

    def __init__(self, redis_url: str | None = None) -> None:
        self._redis_url = redis_url
        self._subscribers: set[_Subscriber] = set()
        self._lock = Lock()
        self._publisher: Any | None = None

    def _publisher_connection(self) -> Any:
        if self._publisher is None:
            try:
                import redis
            except ImportError as error:  # pragma: no cover - deployment-only safeguard
                raise RuntimeError("REDIS_URL requires the redis package for handoff notifications") from error
            self._publisher = redis.Redis.from_url(self._redis_url, decode_responses=True)
        return self._publisher

    @staticmethod
    def _put_latest(queue: asyncio.Queue[HandoffEvent], event: HandoffEvent) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        queue.put_nowait(event)

    def _publish_local(self, event: HandoffEvent) -> None:
        with self._lock:
            subscribers = tuple(self._subscribers)
        for subscriber in subscribers:
            subscriber.loop.call_soon_threadsafe(self._put_latest, subscriber.queue, event)

    def publish(self, event: HandoffEvent) -> None:
        """Publish after a committed repository mutation; notification loss is recoverable."""

        if self._redis_url:
            try:
                self._publisher_connection().publish(CHANNEL, json.dumps(event.as_dict(), ensure_ascii=False))
            except Exception:
                # The next manual refresh still returns correct data.  A failed
                # notification must never undo a completed customer operation.
                return
            return
        self._publish_local(event)

    async def _redis_listener(self, queue: asyncio.Queue[HandoffEvent]) -> None:
        if not self._redis_url:
            return
        try:
            import redis.asyncio as redis_async
        except ImportError as error:  # pragma: no cover - deployment-only safeguard
            raise RuntimeError("REDIS_URL requires the redis package for handoff notifications") from error
        client = redis_async.Redis.from_url(self._redis_url, decode_responses=True)
        pubsub = client.pubsub()
        try:
            await pubsub.subscribe(CHANNEL)
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                try:
                    payload = json.loads(message["data"])
                except (KeyError, TypeError, json.JSONDecodeError):
                    continue
                event = HandoffEvent.from_dict(payload) if isinstance(payload, dict) else None
                if event:
                    self._put_latest(queue, event)
        finally:
            await pubsub.unsubscribe(CHANNEL)
            await pubsub.aclose()
            await client.aclose()

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[HandoffEvent]]:
        """Yield a bounded queue. Slow sockets keep only their newest update."""

        queue: asyncio.Queue[HandoffEvent] = asyncio.Queue(maxsize=1)
        subscriber = _Subscriber(asyncio.get_running_loop(), queue)
        with self._lock:
            self._subscribers.add(subscriber)
        listener = asyncio.create_task(self._redis_listener(queue)) if self._redis_url else None
        try:
            yield queue
        finally:
            with self._lock:
                self._subscribers.discard(subscriber)
            if listener:
                listener.cancel()
                try:
                    await listener
                except asyncio.CancelledError:
                    pass

    def close(self) -> None:
        if self._publisher is not None:
            self._publisher.close()
            self._publisher = None

"""投诉和退换货记录仓储：本地内存与 PostgreSQL 可切换。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from itertools import count
from threading import Lock
from typing import Any, Protocol


@dataclass(frozen=True)
class HandoffTicket:
    """可由人工坐席领取的脱敏转人工工单。"""

    ticket_id: str
    reason: str
    summary: str
    status: str
    assigned_agent: str | None = None
    conversation_id: str = ""
    customer_username: str = ""
    merchant_username: str = ""
    order_number: str = ""
    created_at: str = ""
    priority: str = "normal"
    sla_due_at: str = ""
    resolution_note: str = ""
    customer_rating: int | None = None
    customer_feedback: str = ""


@dataclass(frozen=True)
class HandoffMessage:
    """人工会话中的一条已脱敏消息；内容只可由对应顾客或已认领商家读取。"""

    message_id: int
    sender_role: str
    content: str
    created_at: str = ""


class AfterSalesRepository(Protocol):
    def create_complaint(self, summary: str) -> str: ...

    def create_return_request(self, order_number: str, reason: str) -> str: ...

    def create_privacy_request(self, customer_username: str) -> str: ...

    def create_handoff(
        self,
        reason: str,
        summary: str,
        conversation_id: str = "",
        customer_username: str = "",
        priority: str = "normal",
        merchant_username: str = "",
        order_number: str = "",
    ) -> str: ...

    def list_handoffs(
        self,
        merchant_username: str | None = None,
        customer_username: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[HandoffTicket]: ...

    def get_handoff(self, ticket_id: str) -> HandoffTicket | None: ...

    def claim_handoff(self, ticket_id: str, agent_name: str, merchant_username: str) -> HandoffTicket | None: ...

    def add_handoff_message(self, ticket_id: str, sender_role: str, content: str) -> HandoffMessage | None: ...

    def list_handoff_messages(self, ticket_id: str) -> list[HandoffMessage]: ...

    def complete_handoff(self, ticket_id: str, agent_name: str, resolution_note: str = "") -> HandoffTicket | None: ...

    def cancel_handoff(self, ticket_id: str, customer_username: str) -> HandoffTicket | None: ...

    def release_handoff(self, ticket_id: str, agent_name: str, merchant_username: str) -> HandoffTicket | None: ...

    def rate_handoff(self, ticket_id: str, customer_username: str, rating: int, feedback: str) -> HandoffTicket | None: ...

    def expire_overdue_handoffs(self) -> list[HandoffTicket]: ...

    def record_audit_event(self, event_type: str, actor_username: str, subject: str, detail: str = "") -> None: ...

    def list_audit_events(self, limit: int = 100, offset: int = 0) -> list[dict[str, str]]: ...

    def is_healthy(self) -> bool: ...

    def close(self) -> None: ...


class MemoryAfterSalesRepository:
    """本地演示默认实现；测试不需要 PostgreSQL 服务。"""

    def __init__(self) -> None:
        self._complaints = count(1)
        self._returns = count(1)
        self._privacy = count(1)
        self._handoffs = count(1)
        self._handoff_messages = count(1)
        self._handoff_tickets: dict[str, HandoffTicket] = {}
        self._handoff_message_records: dict[str, list[HandoffMessage]] = {}
        self._audit_events: list[dict[str, str]] = []
        self._handoff_lock = Lock()

    def create_complaint(self, summary: str) -> str:
        return f"CMP-{next(self._complaints):06d}"

    def create_return_request(self, order_number: str, reason: str) -> str:
        return f"RET-{next(self._returns):06d}"

    def create_privacy_request(self, customer_username: str) -> str:
        return f"PRV-{next(self._privacy):06d}"

    def create_handoff(
        self,
        reason: str,
        summary: str,
        conversation_id: str = "",
        customer_username: str = "",
        priority: str = "normal",
        merchant_username: str = "",
        order_number: str = "",
    ) -> str:
        ticket_id = f"HND-{next(self._handoffs):06d}"
        created_at = datetime.now(timezone.utc)
        ticket = HandoffTicket(
            ticket_id=ticket_id,
            reason=reason,
            summary=summary,
            status="queued",
            conversation_id=conversation_id,
            customer_username=customer_username,
            merchant_username=merchant_username,
            order_number=order_number,
            created_at=created_at.isoformat(),
            priority=priority,
            sla_due_at=(created_at + timedelta(minutes=15 if priority == "high" else 60)).isoformat(),
        )
        with self._handoff_lock:
            self._handoff_tickets[ticket_id] = ticket
            self._handoff_message_records[ticket_id] = []
        return ticket_id

    def list_handoffs(
        self,
        merchant_username: str | None = None,
        customer_username: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[HandoffTicket]:
        with self._handoff_lock:
            tickets = self._handoff_tickets.values()
            if merchant_username:
                tickets = (
                    ticket
                    for ticket in tickets
                    if ticket.merchant_username.casefold() == merchant_username.casefold()
                )
            if customer_username:
                tickets = (
                    ticket
                    for ticket in tickets
                    if ticket.customer_username.casefold() == customer_username.casefold()
                )
            return sorted(
                tickets,
                key=lambda ticket: (ticket.priority != "high", ticket.created_at),
            )[offset : offset + limit]

    def get_handoff(self, ticket_id: str) -> HandoffTicket | None:
        with self._handoff_lock:
            return self._handoff_tickets.get(ticket_id)

    def claim_handoff(self, ticket_id: str, agent_name: str, merchant_username: str) -> HandoffTicket | None:
        with self._handoff_lock:
            ticket = self._handoff_tickets.get(ticket_id)
            if (
                ticket is None
                or ticket.status != "queued"
                or ticket.merchant_username.casefold() != merchant_username.casefold()
            ):
                return None
            claimed_ticket = replace(ticket, status="claimed", assigned_agent=agent_name)
            self._handoff_tickets[ticket_id] = claimed_ticket
            return claimed_ticket

    def add_handoff_message(self, ticket_id: str, sender_role: str, content: str) -> HandoffMessage | None:
        with self._handoff_lock:
            if ticket_id not in self._handoff_tickets:
                return None
            message = HandoffMessage(
                next(self._handoff_messages),
                sender_role,
                content,
                datetime.now(timezone.utc).isoformat(),
            )
            self._handoff_message_records[ticket_id].append(message)
            return message

    def list_handoff_messages(self, ticket_id: str) -> list[HandoffMessage]:
        with self._handoff_lock:
            return list(self._handoff_message_records.get(ticket_id, []))

    def complete_handoff(self, ticket_id: str, agent_name: str, resolution_note: str = "") -> HandoffTicket | None:
        with self._handoff_lock:
            ticket = self._handoff_tickets.get(ticket_id)
            if ticket is None or ticket.status != "claimed" or ticket.assigned_agent != agent_name:
                return None
            completed_ticket = replace(ticket, status="completed", resolution_note=resolution_note)
            self._handoff_tickets[ticket_id] = completed_ticket
            return completed_ticket

    def cancel_handoff(self, ticket_id: str, customer_username: str) -> HandoffTicket | None:
        with self._handoff_lock:
            ticket = self._handoff_tickets.get(ticket_id)
            if ticket is None or ticket.status not in {"queued", "claimed"} or ticket.customer_username.casefold() != customer_username.casefold():
                return None
            cancelled = replace(ticket, status="cancelled")
            self._handoff_tickets[ticket_id] = cancelled
            return cancelled

    def release_handoff(self, ticket_id: str, agent_name: str, merchant_username: str) -> HandoffTicket | None:
        with self._handoff_lock:
            ticket = self._handoff_tickets.get(ticket_id)
            if (
                ticket is None
                or ticket.status != "claimed"
                or ticket.assigned_agent != agent_name
                or ticket.merchant_username.casefold() != merchant_username.casefold()
            ):
                return None
            released = replace(ticket, status="queued", assigned_agent=None)
            self._handoff_tickets[ticket_id] = released
            return released

    def rate_handoff(self, ticket_id: str, customer_username: str, rating: int, feedback: str) -> HandoffTicket | None:
        with self._handoff_lock:
            ticket = self._handoff_tickets.get(ticket_id)
            if ticket is None or ticket.status != "completed" or ticket.customer_username.casefold() != customer_username.casefold():
                return None
            rated = replace(ticket, customer_rating=rating, customer_feedback=feedback)
            self._handoff_tickets[ticket_id] = rated
            return rated

    def expire_overdue_handoffs(self) -> list[HandoffTicket]:
        now = datetime.now(timezone.utc)
        expired: list[HandoffTicket] = []
        with self._handoff_lock:
            for ticket_id, ticket in self._handoff_tickets.items():
                if ticket.status not in {"queued", "claimed"} or not ticket.sla_due_at:
                    continue
                if datetime.fromisoformat(ticket.sla_due_at) >= now:
                    continue
                expired_ticket = replace(ticket, status="expired")
                self._handoff_tickets[ticket_id] = expired_ticket
                expired.append(expired_ticket)
        return expired

    def record_audit_event(self, event_type: str, actor_username: str, subject: str, detail: str = "") -> None:
        with self._handoff_lock:
            self._audit_events.append({"event_type": event_type, "actor_username": actor_username, "subject": subject, "detail": detail, "created_at": datetime.now(timezone.utc).isoformat()})

    def list_audit_events(self, limit: int = 100, offset: int = 0) -> list[dict[str, str]]:
        with self._handoff_lock:
            return list(reversed(self._audit_events))[offset : offset + limit]

    def is_healthy(self) -> bool:
        return True

    def close(self) -> None:
        return None


class PostgresAfterSalesRepository:
    """生产仓储。驱动延迟导入，连接失败由 Agent 安全转人工。"""

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        self._pool: Any | None = None
        self._pool_lock = Lock()

    def _connection_pool(self) -> Any:
        """Create one bounded pool per repository instead of one connection per operation."""

        with self._pool_lock:
            if self._pool is None:
                try:
                    from psycopg_pool import ConnectionPool
                except ImportError as error:  # pragma: no cover - deployment-only safeguard
                    raise RuntimeError("DATABASE_URL requires psycopg_pool to manage connections") from error
                self._pool = ConnectionPool(
                    conninfo=self._database_url,
                    min_size=1,
                    max_size=10,
                    timeout=5,
                    open=True,
                )
            return self._pool

    def _connect(self):
        return self._connection_pool().connection()

    def is_healthy(self) -> bool:
        try:
            with self._connect() as connection:
                connection.execute("SELECT 1").fetchone()
            return True
        except Exception:
            return False

    def close(self) -> None:
        with self._pool_lock:
            if self._pool is not None:
                self._pool.close()
                self._pool = None

    def _create(self, case_type: str, reference: str, summary: str, prefix: str) -> str:
        with self._connect() as connection:
            cursor = connection.execute(
                "INSERT INTO after_sales_cases (case_type, reference, summary) VALUES (%s, %s, %s) RETURNING id",
                (case_type, reference, summary),
            )
            row = cursor.fetchone()
            return f"{prefix}-{row[0]:06d}"

    def create_complaint(self, summary: str) -> str:
        return self._create("complaint", "", summary, "CMP")

    def create_return_request(self, order_number: str, reason: str) -> str:
        return self._create("return", order_number, reason, "RET")

    def create_privacy_request(self, customer_username: str) -> str:
        return self._create("privacy", customer_username, "deletion_request", "PRV")

    def create_handoff(
        self,
        reason: str,
        summary: str,
        conversation_id: str = "",
        customer_username: str = "",
        priority: str = "normal",
        merchant_username: str = "",
        order_number: str = "",
    ) -> str:
        sla_due_at = datetime.now(timezone.utc) + timedelta(minutes=15 if priority == "high" else 60)
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO after_sales_cases (case_type, reference, summary, status, conversation_id, customer_username, merchant_username, order_number, priority, sla_due_at)
                VALUES (%s, %s, %s, 'queued', %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                ("handoff", reason, summary, conversation_id, customer_username, merchant_username, order_number, priority, sla_due_at),
            )
            row = cursor.fetchone()
            return f"HND-{row[0]:06d}"

    def list_handoffs(
        self,
        merchant_username: str | None = None,
        customer_username: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[HandoffTicket]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, reference, summary, status, assigned_agent, conversation_id, customer_username, merchant_username, order_number, resolution_note, customer_rating, customer_feedback, created_at, priority, sla_due_at
                FROM after_sales_cases
                WHERE case_type = 'handoff'
                  AND (%s IS NULL OR LOWER(merchant_username) = LOWER(%s))
                  AND (%s IS NULL OR LOWER(customer_username) = LOWER(%s))
                ORDER BY CASE WHEN priority = 'high' THEN 0 ELSE 1 END, created_at ASC
                LIMIT %s OFFSET %s
                """
            , (merchant_username, merchant_username, customer_username, customer_username, limit, offset)).fetchall()
        return [
            HandoffTicket(
                ticket_id=f"HND-{row[0]:06d}",
                reason=row[1],
                summary=row[2],
                status=row[3],
                assigned_agent=row[4],
                conversation_id=row[5],
                customer_username=row[6],
                merchant_username=row[7],
                order_number=row[8],
                resolution_note=row[9] or "",
                customer_rating=row[10],
                customer_feedback=row[11] or "",
                created_at=row[12].isoformat(),
                priority=row[13],
                sla_due_at=row[14].isoformat() if row[14] else "",
            )
            for row in rows
        ]

    def claim_handoff(self, ticket_id: str, agent_name: str, merchant_username: str) -> HandoffTicket | None:
        try:
            numeric_id = int(ticket_id.removeprefix("HND-"))
        except ValueError:
            return None
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE after_sales_cases
                SET status = 'claimed', assigned_agent = %s
                WHERE id = %s AND case_type = 'handoff' AND status = 'queued' AND LOWER(merchant_username) = LOWER(%s)
                RETURNING reference, summary, status, assigned_agent, conversation_id, customer_username, merchant_username, order_number, resolution_note, customer_rating, customer_feedback, created_at, priority, sla_due_at
                """,
                (agent_name, numeric_id, merchant_username),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        return HandoffTicket(
            ticket_id=f"HND-{numeric_id:06d}",
            reason=row[0],
            summary=row[1],
            status=row[2],
            assigned_agent=row[3],
            conversation_id=row[4],
            customer_username=row[5],
            merchant_username=row[6],
            order_number=row[7],
            resolution_note=row[8] or "",
            customer_rating=row[9],
            customer_feedback=row[10] or "",
            created_at=row[11].isoformat(),
            priority=row[12],
            sla_due_at=row[13].isoformat() if row[13] else "",
        )

    @staticmethod
    def _numeric_handoff_id(ticket_id: str) -> int | None:
        try:
            return int(ticket_id.removeprefix("HND-"))
        except ValueError:
            return None

    def get_handoff(self, ticket_id: str) -> HandoffTicket | None:
        numeric_id = self._numeric_handoff_id(ticket_id)
        if numeric_id is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT reference, summary, status, assigned_agent, conversation_id, customer_username, merchant_username, order_number, resolution_note, customer_rating, customer_feedback, created_at, priority, sla_due_at
                FROM after_sales_cases
                WHERE id = %s AND case_type = 'handoff'
                """,
                (numeric_id,),
            ).fetchone()
        if row is None:
            return None
        return HandoffTicket(
            ticket_id=f"HND-{numeric_id:06d}",
            reason=row[0],
            summary=row[1],
            status=row[2],
            assigned_agent=row[3],
            conversation_id=row[4],
            customer_username=row[5],
            merchant_username=row[6],
            order_number=row[7],
            resolution_note=row[8] or "",
            customer_rating=row[9],
            customer_feedback=row[10] or "",
            created_at=row[11].isoformat(),
            priority=row[12],
            sla_due_at=row[13].isoformat() if row[13] else "",
        )

    def add_handoff_message(self, ticket_id: str, sender_role: str, content: str) -> HandoffMessage | None:
        numeric_id = self._numeric_handoff_id(ticket_id)
        if numeric_id is None:
            return None
        with self._connect() as connection:
            exists = connection.execute(
                "SELECT 1 FROM after_sales_cases WHERE id = %s AND case_type = 'handoff'",
                (numeric_id,),
            ).fetchone()
            if exists is None:
                return None
            row = connection.execute(
                """
                INSERT INTO handoff_messages (ticket_id, sender_role, content)
                VALUES (%s, %s, %s)
                RETURNING id, created_at
                """,
                (f"HND-{numeric_id:06d}", sender_role, content),
            ).fetchone()
        return HandoffMessage(message_id=row[0], sender_role=sender_role, content=content, created_at=row[1].isoformat())

    def list_handoff_messages(self, ticket_id: str) -> list[HandoffMessage]:
        numeric_id = self._numeric_handoff_id(ticket_id)
        if numeric_id is None:
            return []
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, sender_role, content, created_at
                FROM handoff_messages
                WHERE ticket_id = %s
                ORDER BY id ASC
                """,
                (f"HND-{numeric_id:06d}",),
            ).fetchall()
        return [HandoffMessage(message_id=row[0], sender_role=row[1], content=row[2], created_at=row[3].isoformat()) for row in rows]

    def complete_handoff(self, ticket_id: str, agent_name: str, resolution_note: str = "") -> HandoffTicket | None:
        numeric_id = self._numeric_handoff_id(ticket_id)
        if numeric_id is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE after_sales_cases
                SET status = 'completed', resolution_note = %s, updated_at = NOW()
                WHERE id = %s AND case_type = 'handoff' AND status = 'claimed' AND assigned_agent = %s
                RETURNING reference, summary, status, assigned_agent, conversation_id, customer_username, merchant_username, order_number, resolution_note, customer_rating, customer_feedback, created_at, priority, sla_due_at
                """,
                (resolution_note, numeric_id, agent_name),
            ).fetchone()
        if row is None:
            return None
        return HandoffTicket(
            ticket_id=f"HND-{numeric_id:06d}",
            reason=row[0],
            summary=row[1],
            status=row[2],
            assigned_agent=row[3],
            conversation_id=row[4],
            customer_username=row[5],
            merchant_username=row[6],
            order_number=row[7],
            resolution_note=row[8] or "",
            customer_rating=row[9],
            customer_feedback=row[10] or "",
            created_at=row[11].isoformat(),
            priority=row[12],
            sla_due_at=row[13].isoformat() if row[13] else "",
        )

    def cancel_handoff(self, ticket_id: str, customer_username: str) -> HandoffTicket | None:
        numeric_id = self._numeric_handoff_id(ticket_id)
        if numeric_id is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE after_sales_cases
                SET status = 'cancelled', updated_at = NOW()
                WHERE id = %s AND case_type = 'handoff' AND status IN ('queued', 'claimed')
                  AND LOWER(customer_username) = LOWER(%s)
                RETURNING id
                """,
                (numeric_id, customer_username),
            ).fetchone()
        return self.get_handoff(ticket_id) if row else None

    def release_handoff(self, ticket_id: str, agent_name: str, merchant_username: str) -> HandoffTicket | None:
        numeric_id = self._numeric_handoff_id(ticket_id)
        if numeric_id is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE after_sales_cases
                SET status = 'queued', assigned_agent = NULL, updated_at = NOW()
                WHERE id = %s AND case_type = 'handoff' AND status = 'claimed'
                  AND assigned_agent = %s AND LOWER(merchant_username) = LOWER(%s)
                RETURNING id
                """,
                (numeric_id, agent_name, merchant_username),
            ).fetchone()
        return self.get_handoff(ticket_id) if row else None

    def rate_handoff(self, ticket_id: str, customer_username: str, rating: int, feedback: str) -> HandoffTicket | None:
        numeric_id = self._numeric_handoff_id(ticket_id)
        if numeric_id is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE after_sales_cases
                SET customer_rating = %s, customer_feedback = %s, updated_at = NOW()
                WHERE id = %s AND case_type = 'handoff' AND status = 'completed'
                  AND LOWER(customer_username) = LOWER(%s)
                RETURNING id
                """,
                (rating, feedback, numeric_id, customer_username),
            ).fetchone()
        return self.get_handoff(ticket_id) if row else None

    def expire_overdue_handoffs(self) -> list[HandoffTicket]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                UPDATE after_sales_cases
                SET status = 'expired', updated_at = NOW()
                WHERE case_type = 'handoff' AND status IN ('queued', 'claimed')
                  AND sla_due_at IS NOT NULL AND sla_due_at < NOW()
                RETURNING id
                """
            ).fetchall()
        return [ticket for (numeric_id,) in rows if (ticket := self.get_handoff(f"HND-{numeric_id:06d}"))]

    def record_audit_event(self, event_type: str, actor_username: str, subject: str, detail: str = "") -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO audit_events (event_type, actor_username, subject, detail) VALUES (%s, %s, %s, %s)",
                (event_type, actor_username, subject, detail),
            )

    def list_audit_events(self, limit: int = 100, offset: int = 0) -> list[dict[str, str]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT event_type, actor_username, subject, detail, created_at FROM audit_events ORDER BY id DESC LIMIT %s OFFSET %s",
                (limit, offset),
            ).fetchall()
        return [
            {"event_type": row[0], "actor_username": row[1], "subject": row[2], "detail": row[3], "created_at": row[4].isoformat()}
            for row in rows
        ]


def build_after_sales_repository(database_url: str | None) -> AfterSalesRepository:
    return PostgresAfterSalesRepository(database_url) if database_url else MemoryAfterSalesRepository()

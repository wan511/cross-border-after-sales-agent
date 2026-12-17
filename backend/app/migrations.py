"""Versioned PostgreSQL schema migrations.

Repository methods must only read and write business data.  Schema changes run
once during application startup (or via ``python -m backend.app.migrations``),
which keeps normal requests free from DDL locks.
"""

from __future__ import annotations

from collections.abc import Iterable


Migration = tuple[int, tuple[str, ...]]


MIGRATIONS: tuple[Migration, ...] = (
    (
        1,
        (
            """
            CREATE TABLE IF NOT EXISTS service_accounts (
                id BIGSERIAL PRIMARY KEY,
                username TEXT NOT NULL,
                normalized_username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'customer', 'merchant')),
                status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'pending', 'disabled')),
                session_version INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS after_sales_cases (
                id BIGSERIAL PRIMARY KEY,
                case_type TEXT NOT NULL,
                reference TEXT NOT NULL,
                summary TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'completed',
                assigned_agent TEXT,
                conversation_id TEXT NOT NULL DEFAULT '',
                customer_username TEXT NOT NULL DEFAULT '',
                merchant_username TEXT NOT NULL DEFAULT '',
                order_number TEXT NOT NULL DEFAULT '',
                priority TEXT NOT NULL DEFAULT 'normal',
                sla_due_at TIMESTAMPTZ,
                resolution_note TEXT NOT NULL DEFAULT '',
                customer_rating SMALLINT,
                customer_feedback TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS handoff_messages (
                id BIGSERIAL PRIMARY KEY,
                ticket_id TEXT NOT NULL,
                sender_role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id BIGSERIAL PRIMARY KEY,
                event_type TEXT NOT NULL,
                actor_username TEXT NOT NULL,
                subject TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """,
        ),
    ),
    # Upgrade installations created before the role-separated workspace.
    (
        2,
        (
            "ALTER TABLE service_accounts ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'active'",
            "ALTER TABLE service_accounts ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE service_accounts DROP CONSTRAINT IF EXISTS service_accounts_role_check",
            "ALTER TABLE service_accounts ADD CONSTRAINT service_accounts_role_check CHECK (role IN ('admin', 'customer', 'merchant'))",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'completed'",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS assigned_agent TEXT",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS conversation_id TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS customer_username TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS merchant_username TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS order_number TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS priority TEXT NOT NULL DEFAULT 'normal'",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS sla_due_at TIMESTAMPTZ",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS resolution_note TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS customer_rating SMALLINT",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS customer_feedback TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE after_sales_cases ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()",
            "CREATE TABLE IF NOT EXISTS handoff_messages (id BIGSERIAL PRIMARY KEY, ticket_id TEXT NOT NULL, sender_role TEXT NOT NULL, content TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())",
            "CREATE TABLE IF NOT EXISTS audit_events (id BIGSERIAL PRIMARY KEY, event_type TEXT NOT NULL, actor_username TEXT NOT NULL, subject TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())",
        ),
    ),
    (
        3,
        (
            "CREATE INDEX IF NOT EXISTS idx_handoff_merchant_queue ON after_sales_cases (merchant_username, status, priority, created_at) WHERE case_type = 'handoff'",
            "CREATE INDEX IF NOT EXISTS idx_handoff_customer_history ON after_sales_cases (customer_username, created_at DESC) WHERE case_type = 'handoff'",
            "CREATE INDEX IF NOT EXISTS idx_handoff_messages_ticket ON handoff_messages (ticket_id, id)",
            "CREATE INDEX IF NOT EXISTS idx_audit_events_subject ON audit_events (subject, created_at DESC)",
        ),
    ),
    (
        4,
        (
            """
            CREATE TABLE IF NOT EXISTS merchant_products (
                id BIGSERIAL PRIMARY KEY,
                merchant_username TEXT NOT NULL,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
                stock_quantity INTEGER NOT NULL CHECK (stock_quantity >= 0),
                status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_merchant_products_owner_created ON merchant_products (merchant_username, created_at DESC)",
        ),
    ),
)


def _apply_statements(connection, statements: Iterable[str]) -> None:
    for statement in statements:
        connection.execute(statement)


def run_database_migrations(database_url: str | None) -> None:
    """Apply each migration exactly once under a PostgreSQL advisory lock."""

    if not database_url:
        return
    try:
        import psycopg
    except ImportError as error:  # pragma: no cover - deployment-only safeguard
        raise RuntimeError("DATABASE_URL requires psycopg to run migrations") from error

    with psycopg.connect(database_url) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(73421901)")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"
        )
        applied = {row[0] for row in connection.execute("SELECT version FROM schema_migrations").fetchall()}
        for version, statements in MIGRATIONS:
            if version in applied:
                continue
            _apply_statements(connection, statements)
            connection.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))


if __name__ == "__main__":  # pragma: no cover - convenience entry point
    from .settings import load_settings

    run_database_migrations(load_settings().database_url)

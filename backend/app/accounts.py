"""顾客和商家账号的最小仓储实现：本地内存开发、PostgreSQL 部署可切换。"""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Any, Literal, Protocol


AccountRole = Literal["admin", "customer", "merchant"]
AccountStatus = Literal["active", "pending", "disabled"]


@dataclass(frozen=True)
class ServiceAccount:
    username: str
    password_hash: str
    role: AccountRole
    status: AccountStatus
    session_version: int = 1


class AccountRepository(Protocol):
    def get(self, username: str) -> ServiceAccount | None: ...

    def create(
        self,
        username: str,
        password_hash: str,
        role: AccountRole,
        status: AccountStatus,
    ) -> ServiceAccount | None: ...

    def list_pending_merchants(self) -> list[ServiceAccount]: ...

    def approve_merchant(self, username: str) -> ServiceAccount | None: ...

    def list_accounts(self) -> list[ServiceAccount]: ...

    def set_status(self, username: str, status: AccountStatus) -> ServiceAccount | None: ...

    def update_password(self, username: str, password_hash: str) -> ServiceAccount | None: ...

    def revoke_sessions(self, username: str) -> ServiceAccount | None: ...

    def is_healthy(self) -> bool: ...

    def close(self) -> None: ...


class MemoryAccountRepository:
    """本地演示账号仓储；服务重启后账号重置，生产环境应配置 PostgreSQL。"""

    def __init__(self) -> None:
        self._accounts: dict[str, ServiceAccount] = {}
        self._lock = Lock()

    @staticmethod
    def _key(username: str) -> str:
        return username.casefold()

    def get(self, username: str) -> ServiceAccount | None:
        with self._lock:
            return self._accounts.get(self._key(username))

    def create(
        self,
        username: str,
        password_hash: str,
        role: AccountRole,
        status: AccountStatus,
    ) -> ServiceAccount | None:
        with self._lock:
            key = self._key(username)
            if key in self._accounts:
                return None
            account = ServiceAccount(username=username, password_hash=password_hash, role=role, status=status)
            self._accounts[key] = account
            return account

    def list_pending_merchants(self) -> list[ServiceAccount]:
        with self._lock:
            return [
                account
                for account in self._accounts.values()
                if account.role == "merchant" and account.status == "pending"
            ]

    def approve_merchant(self, username: str) -> ServiceAccount | None:
        with self._lock:
            key = self._key(username)
            account = self._accounts.get(key)
            if account is None or account.role != "merchant" or account.status != "pending":
                return None
            approved = ServiceAccount(
                username=account.username,
                password_hash=account.password_hash,
                role=account.role,
                status="active",
            )
            self._accounts[key] = approved
            return approved

    def list_accounts(self) -> list[ServiceAccount]:
        with self._lock:
            return list(sorted(self._accounts.values(), key=lambda account: account.username.casefold()))

    def set_status(self, username: str, status: AccountStatus) -> ServiceAccount | None:
        with self._lock:
            key = self._key(username)
            account = self._accounts.get(key)
            if account is None:
                return None
            updated = ServiceAccount(
                username=account.username,
                password_hash=account.password_hash,
                role=account.role,
                status=status,
                session_version=account.session_version + 1,
            )
            self._accounts[key] = updated
            return updated

    def update_password(self, username: str, password_hash: str) -> ServiceAccount | None:
        with self._lock:
            key = self._key(username)
            account = self._accounts.get(key)
            if account is None:
                return None
            updated = ServiceAccount(
                username=account.username,
                password_hash=password_hash,
                role=account.role,
                status=account.status,
                session_version=account.session_version + 1,
            )
            self._accounts[key] = updated
            return updated

    def revoke_sessions(self, username: str) -> ServiceAccount | None:
        with self._lock:
            key = self._key(username)
            account = self._accounts.get(key)
            if account is None:
                return None
            updated = ServiceAccount(
                username=account.username,
                password_hash=account.password_hash,
                role=account.role,
                status=account.status,
                session_version=account.session_version + 1,
            )
            self._accounts[key] = updated
            return updated

    def is_healthy(self) -> bool:
        return True

    def close(self) -> None:
        return None


class PostgresAccountRepository:
    """部署环境使用 PostgreSQL 存储账号哈希，绝不保存明文密码。"""

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        self._pool: Any | None = None
        self._pool_lock = Lock()

    def _connection_pool(self) -> Any:
        """Create one bounded pool per repository instead of one TCP connection per request."""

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

    def get(self, username: str) -> ServiceAccount | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT username, password_hash, role, status, session_version
                FROM service_accounts
                WHERE normalized_username = %s
                """,
                (username.casefold(),),
            ).fetchone()
        return ServiceAccount(username=row[0], password_hash=row[1], role=row[2], status=row[3], session_version=row[4]) if row else None

    def create(
        self,
        username: str,
        password_hash: str,
        role: AccountRole,
        status: AccountStatus,
    ) -> ServiceAccount | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                INSERT INTO service_accounts (username, normalized_username, password_hash, role, status, session_version)
                VALUES (%s, %s, %s, %s, %s, 1)
                ON CONFLICT (normalized_username) DO NOTHING
                RETURNING username, password_hash, role, status, session_version
                """,
                (username, username.casefold(), password_hash, role, status),
            ).fetchone()
        return ServiceAccount(username=row[0], password_hash=row[1], role=row[2], status=row[3], session_version=row[4]) if row else None

    def list_pending_merchants(self) -> list[ServiceAccount]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT username, password_hash, role, status, session_version
                FROM service_accounts
                WHERE role = 'merchant' AND status = 'pending'
                ORDER BY created_at ASC
                """
            ).fetchall()
        return [ServiceAccount(username=row[0], password_hash=row[1], role=row[2], status=row[3], session_version=row[4]) for row in rows]

    def approve_merchant(self, username: str) -> ServiceAccount | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE service_accounts
                SET status = 'active'
                WHERE normalized_username = %s AND role = 'merchant' AND status = 'pending'
                RETURNING username, password_hash, role, status, session_version
                """,
                (username.casefold(),),
            ).fetchone()
        return ServiceAccount(username=row[0], password_hash=row[1], role=row[2], status=row[3], session_version=row[4]) if row else None

    def list_accounts(self) -> list[ServiceAccount]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT username, password_hash, role, status, session_version
                FROM service_accounts
                ORDER BY normalized_username ASC
                """
            ).fetchall()
        return [ServiceAccount(username=row[0], password_hash=row[1], role=row[2], status=row[3], session_version=row[4]) for row in rows]

    def set_status(self, username: str, status: AccountStatus) -> ServiceAccount | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE service_accounts
                SET status = %s, session_version = session_version + 1
                WHERE normalized_username = %s
                RETURNING username, password_hash, role, status, session_version
                """,
                (status, username.casefold()),
            ).fetchone()
        return ServiceAccount(username=row[0], password_hash=row[1], role=row[2], status=row[3], session_version=row[4]) if row else None

    def update_password(self, username: str, password_hash: str) -> ServiceAccount | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE service_accounts
                SET password_hash = %s, session_version = session_version + 1
                WHERE normalized_username = %s
                RETURNING username, password_hash, role, status, session_version
                """,
                (password_hash, username.casefold()),
            ).fetchone()
        return ServiceAccount(username=row[0], password_hash=row[1], role=row[2], status=row[3], session_version=row[4]) if row else None

    def revoke_sessions(self, username: str) -> ServiceAccount | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                UPDATE service_accounts
                SET session_version = session_version + 1
                WHERE normalized_username = %s
                RETURNING username, password_hash, role, status, session_version
                """,
                (username.casefold(),),
            ).fetchone()
        return ServiceAccount(username=row[0], password_hash=row[1], role=row[2], status=row[3], session_version=row[4]) if row else None


def build_account_repository(database_url: str | None) -> AccountRepository:
    return PostgresAccountRepository(database_url) if database_url else MemoryAccountRepository()

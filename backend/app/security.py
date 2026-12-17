"""鉴权、会话、限流与日志脱敏的无外部依赖实现。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from threading import Lock
from typing import Any


PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
ORDER_PATTERN = re.compile(r"\bORD-\d{6}\b", re.IGNORECASE)
SECRET_PATTERN = re.compile(
    r"(?i)\b((?:[a-z0-9]+[_-])?api[_-]?(?:key|auth[_-]?token)|admin[_-]?(?:password|session[_-]?secret)|authorization|bearer|secret|token|password)\b\s*[:=]\s*([^\s,;]+)"
)


def redact_sensitive_text(text: str) -> str:
    """遮蔽常见手机号、订单号和密钥形式，日志中不保留原值。"""

    redacted = PHONE_PATTERN.sub("[REDACTED_PHONE]", text)
    redacted = ORDER_PATTERN.sub("[REDACTED_ORDER]", redacted)
    return SECRET_PATTERN.sub(lambda match: f"{match.group(1)}=[REDACTED_SECRET]", redacted)


class RedactingFilter(logging.Filter):
    """即使调用方误把敏感字段写入日志，也会先进行遮蔽。"""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_sensitive_text(record.getMessage())
        record.args = ()
        return True


def configure_security_logger() -> logging.Logger:
    """项目日志只记录安全事件；请求正文、Cookie 和鉴权头均不记录。"""

    logger = logging.getLogger("customer_service.security")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.addFilter(RedactingFilter())
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


def generate_password_hash(password: str) -> str:
    """生成用于 ADMIN_PASSWORD_HASH 的 scrypt 格式哈希。"""

    if len(password) < 12:
        raise ValueError("管理员密码至少需要 12 个字符。")
    salt = secrets.token_bytes(16)
    derived_key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return "scrypt$16384$8$1${}${}".format(
        salt.hex(),
        derived_key.hex(),
    )


def verify_password(password: str, encoded_hash: str) -> bool:
    """使用恒定时间比较验证管理员密码，不接受未知哈希格式。"""

    try:
        algorithm, raw_n, raw_r, raw_p, raw_salt, raw_key = encoded_hash.split("$")
        if algorithm != "scrypt":
            return False
        expected_key = bytes.fromhex(raw_key)
        actual_key = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(raw_salt),
            n=int(raw_n),
            r=int(raw_r),
            p=int(raw_p),
            dklen=len(expected_key),
        )
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(actual_key, expected_key)


def _base64url_encode(raw_value: bytes) -> str:
    return base64.urlsafe_b64encode(raw_value).rstrip(b"=").decode("ascii")


def _base64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def create_role_session(
    session_secret: str,
    ttl_seconds: int,
    role: str,
    subject: str | None = None,
    session_version: int | None = None,
) -> str:
    """创建短期、签名的角色会话 Cookie 值。"""

    payload = {"role": role, "exp": int(time.time()) + ttl_seconds}
    if subject:
        payload["sub"] = subject
    if session_version is not None:
        payload["sv"] = session_version
    encoded_payload = _base64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(
        session_secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{encoded_payload}.{_base64url_encode(signature)}"


def create_admin_session(session_secret: str, ttl_seconds: int) -> str:
    """兼容原管理员登录的会话创建入口。"""

    return create_role_session(session_secret, ttl_seconds, "admin")


def verify_role_session(session_token: str | None, session_secret: str | None, expected_role: str) -> bool:
    """验证签名、角色和过期时间，任何解析失败均视为未登录。"""

    if not session_token or not session_secret:
        return False
    try:
        encoded_payload, encoded_signature = session_token.split(".", maxsplit=1)
        expected_signature = hmac.new(
            session_secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(_base64url_encode(expected_signature), encoded_signature):
            return False
        payload = json.loads(_base64url_decode(encoded_payload))
        return payload.get("role") == expected_role and int(payload["exp"]) >= int(time.time())
    except (TypeError, ValueError, json.JSONDecodeError):
        return False


def verify_admin_session(session_token: str | None, session_secret: str | None) -> bool:
    """兼容原管理员会话的验证入口。"""

    return verify_role_session(session_token, session_secret, "admin")


def get_role_session_subject(
    session_token: str | None,
    session_secret: str | None,
    expected_role: str,
) -> str | None:
    """读取已验签角色会话中的账号标识；旧管理员会话没有 subject。"""

    if not verify_role_session(session_token, session_secret, expected_role):
        return None
    try:
        encoded_payload, _ = session_token.split(".", maxsplit=1)
        subject = json.loads(_base64url_decode(encoded_payload)).get("sub")
        return subject if isinstance(subject, str) and subject else None
    except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
        return None


def get_role_session_version(
    session_token: str | None,
    session_secret: str | None,
    expected_role: str,
) -> int | None:
    """Return the account session version after signature and role validation."""

    if not verify_role_session(session_token, session_secret, expected_role):
        return None
    try:
        encoded_payload, _ = session_token.split(".", maxsplit=1)
        version = json.loads(_base64url_decode(encoded_payload)).get("sv")
        return version if isinstance(version, int) and version >= 1 else None
    except (AttributeError, TypeError, ValueError, json.JSONDecodeError):
        return None


def verify_totp_code(secret: str | None, code: str | None, now: int | None = None) -> bool:
    """Validate a standard six-digit TOTP code without adding a web dependency."""

    if not secret:
        return True
    if not code or not re.fullmatch(r"\d{6}", code.strip()):
        return False
    try:
        key = base64.b32decode(secret.strip().replace(" ", "").upper(), casefold=True)
    except (ValueError, base64.binascii.Error):
        return False
    timestamp = int(time.time()) if now is None else now
    for offset in (-1, 0, 1):
        counter = (timestamp // 30 + offset).to_bytes(8, "big")
        digest = hmac.new(key, counter, hashlib.sha1).digest()
        start = digest[-1] & 0x0F
        value = (int.from_bytes(digest[start : start + 4], "big") & 0x7FFFFFFF) % 1_000_000
        if hmac.compare_digest(f"{value:06d}", code.strip()):
            return True
    return False


@dataclass
class RateLimiter:
    """进程内固定窗口限流；多实例上线时应替换为网关或 Redis 限流。"""

    window_seconds: int = 60
    _requests: dict[str, deque[float]] = field(default_factory=lambda: defaultdict(deque))
    _lock: Lock = field(default_factory=Lock)

    def check(self, key: str, limit: int, now: float | None = None) -> int | None:
        """允许时返回 None；拒绝时返回建议的 Retry-After 秒数。"""

        current_time = time.monotonic() if now is None else now
        with self._lock:
            requests = self._requests[key]
            while requests and current_time - requests[0] >= self.window_seconds:
                requests.popleft()
            if len(requests) >= limit:
                return max(1, int(self.window_seconds - (current_time - requests[0])) + 1)
            requests.append(current_time)
            return None

    def clear(self) -> None:
        with self._lock:
            self._requests.clear()

    def is_healthy(self) -> bool:
        return True

    def close(self) -> None:
        return None


class RedisRateLimiter:
    """Shared fixed-window limiter used when ``REDIS_URL`` is configured."""

    def __init__(self, redis_url: str, window_seconds: int = 60) -> None:
        self._redis_url = redis_url
        self._window_seconds = window_seconds
        self._client: Any | None = None

    def _connection(self) -> Any:
        if self._client is None:
            try:
                import redis
            except ImportError as error:  # pragma: no cover - deployment-only safeguard
                raise RuntimeError("REDIS_URL requires the redis package") from error
            self._client = redis.Redis.from_url(self._redis_url, decode_responses=True)
        return self._client

    def check(self, key: str, limit: int, now: float | None = None) -> int | None:
        current = time.time() if now is None else now
        bucket = int(current // self._window_seconds)
        redis_key = f"customer-service:rate:{bucket}:{key}"
        pipeline = self._connection().pipeline()
        pipeline.incr(redis_key)
        pipeline.expire(redis_key, self._window_seconds + 1)
        count, _ = pipeline.execute()
        if int(count) <= limit:
            return None
        return max(1, int((bucket + 1) * self._window_seconds - current))

    def is_healthy(self) -> bool:
        try:
            return bool(self._connection().ping())
        except Exception:
            return False

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None


def build_rate_limiter(redis_url: str | None) -> RateLimiter | RedisRateLimiter:
    return RedisRateLimiter(redis_url) if redis_url else RateLimiter()

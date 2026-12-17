"""从部署环境或项目根目录 .env 读取不应进入代码库的配置。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"


def load_dotenv_file(path: Path = ENV_FILE) -> None:
    """加载简单 KEY=VALUE 格式；已有部署环境变量永远优先。"""

    if not path.is_file():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", maxsplit=1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _positive_int(name: str, default: int, maximum: int) -> int:
    raw_value = os.getenv(name, str(default))
    try:
        value = int(raw_value)
    except ValueError as error:
        raise ValueError(f"{name} 必须是整数。") from error
    if value < 1 or value > maximum:
        raise ValueError(f"{name} 必须介于 1 和 {maximum} 之间。")
    return value


def _origins() -> tuple[str, ...]:
    raw_value = os.getenv("ALLOWED_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173")
    return tuple(origin.strip() for origin in raw_value.split(",") if origin.strip())


def _optional_value(name: str) -> str | None:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else None


def _boolean_value(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{name} 必须是 true 或 false。")


@dataclass(frozen=True)
class Settings:
    environment: str
    api_auth_token: str | None
    admin_password_hash: str | None
    admin_session_secret: str | None
    allowed_origins: tuple[str, ...]
    api_rate_limit_per_minute: int
    admin_login_rate_limit_per_minute: int
    admin_session_ttl_seconds: int
    initial_admin_username: str | None = None
    websocket_rate_limit_per_minute: int = 30
    admin_mfa_secret: str | None = None
    kimi_api_key: str | None = None
    kimi_base_url: str = "https://api.moonshot.cn/v1"
    kimi_model: str = "kimi-k2.6"
    kimi_timeout_seconds: int = 20
    kimi_max_output_tokens: int = 512
    intent_classifier_enabled: bool = False
    edge_qwen_base_url: str | None = None
    edge_qwen_api_key: str | None = None
    edge_qwen_model: str = "Qwen3.5-2B-LoRA"
    edge_qwen_timeout_seconds: int = 8
    redis_url: str | None = None
    redis_state_ttl_seconds: int = 1_800
    database_url: str | None = None

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cookie_secure(self) -> bool:
        return self.is_production

    @property
    def kimi_enabled(self) -> bool:
        return bool(self.kimi_api_key)

    @property
    def edge_qwen_enabled(self) -> bool:
        return bool(self.edge_qwen_base_url)

    def validate_for_startup(self) -> None:
        """生产部署缺少安全配置时拒绝启动，避免意外裸奔上线。"""

        if not self.is_production:
            return

        required = {
            "API_AUTH_TOKEN": self.api_auth_token,
            "ADMIN_PASSWORD_HASH": self.admin_password_hash,
            "ADMIN_SESSION_SECRET": self.admin_session_secret,
            "ADMIN_MFA_SECRET": self.admin_mfa_secret,
            "INITIAL_ADMIN_USERNAME": self.initial_admin_username,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise RuntimeError(f"生产环境缺少安全配置：{', '.join(missing)}")
        if len(self.api_auth_token or "") < 32 or len(self.admin_session_secret or "") < 32:
            raise RuntimeError("API_AUTH_TOKEN 和 ADMIN_SESSION_SECRET 至少需要 32 个字符。")
        if not self.allowed_origins:
            raise RuntimeError("生产环境必须设置至少一个 ALLOWED_ORIGINS。")
        if "*" in self.allowed_origins:
            raise RuntimeError("生产环境不能使用通配符 ALLOWED_ORIGINS。")
        if not (self.admin_password_hash or "").startswith("scrypt$"):
            raise RuntimeError("ADMIN_PASSWORD_HASH 必须是 scrypt 格式哈希。")


def load_settings() -> Settings:
    load_dotenv_file()
    environment = os.getenv("APP_ENV", "development").strip().lower()
    if environment not in {"development", "test", "production"}:
        raise ValueError("APP_ENV 只能是 development、test 或 production。")
    return Settings(
        environment=environment,
        api_auth_token=os.getenv("API_AUTH_TOKEN") or None,
        admin_password_hash=os.getenv("ADMIN_PASSWORD_HASH") or None,
        admin_session_secret=os.getenv("ADMIN_SESSION_SECRET") or None,
        allowed_origins=_origins(),
        api_rate_limit_per_minute=_positive_int("API_RATE_LIMIT_PER_MINUTE", 60, 10_000),
        admin_login_rate_limit_per_minute=_positive_int(
            "ADMIN_LOGIN_RATE_LIMIT_PER_MINUTE", 5, 100
        ),
        admin_session_ttl_seconds=_positive_int("ADMIN_SESSION_TTL_SECONDS", 3_600, 86_400),
        initial_admin_username=_optional_value("INITIAL_ADMIN_USERNAME"),
        websocket_rate_limit_per_minute=_positive_int(
            "WEBSOCKET_RATE_LIMIT_PER_MINUTE", 30, 10_000
        ),
        admin_mfa_secret=_optional_value("ADMIN_MFA_SECRET"),
        kimi_api_key=_optional_value("KIMI_API_KEY"),
        kimi_base_url=os.getenv("KIMI_BASE_URL", "https://api.moonshot.cn/v1").rstrip("/"),
        kimi_model=os.getenv("KIMI_MODEL", "kimi-k2.6"),
        kimi_timeout_seconds=_positive_int("KIMI_TIMEOUT_SECONDS", 20, 120),
        kimi_max_output_tokens=_positive_int("KIMI_MAX_OUTPUT_TOKENS", 512, 4_096),
        intent_classifier_enabled=_boolean_value("INTENT_CLASSIFIER_ENABLED"),
        edge_qwen_base_url=_optional_value("EDGE_QWEN_BASE_URL"),
        edge_qwen_api_key=_optional_value("EDGE_QWEN_API_KEY"),
        edge_qwen_model=os.getenv("EDGE_QWEN_MODEL", "Qwen3.5-2B-LoRA"),
        edge_qwen_timeout_seconds=_positive_int("EDGE_QWEN_TIMEOUT_SECONDS", 8, 120),
        redis_url=_optional_value("REDIS_URL"),
        redis_state_ttl_seconds=_positive_int("REDIS_STATE_TTL_SECONDS", 1_800, 86_400),
        database_url=_optional_value("DATABASE_URL"),
    )

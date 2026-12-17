"""提供固定 FAQ 的跨境电商客服接口。"""

import asyncio
import hmac
import json
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass
from time import perf_counter
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_serializer

from .accounts import AccountRole, AccountStatus, ServiceAccount, build_account_repository
from .agent import AgentAction, CustomerServiceAgent
from .catalog import MerchantProduct, build_product_repository
from .events import HandoffEvent, HandoffEventBus
from .intent_classifier import build_intent_classifier
from .knowledge import (
    KnowledgeDataUnavailableError,
    KnowledgeMatch,
    knowledge_data_is_ready,
    reload_knowledge,
    search_knowledge,
)
from .language import Language, detect_language
from .migrations import run_database_migrations
from .metrics import PrometheusMetrics
from .model_router import build_model_router
from .orders import (
    InvalidOrderNumberError,
    OrderAccessDeniedError,
    OrdersDataUnavailableError,
    OrderNotFoundError,
    find_order,
    find_order_for_customer,
    find_order_for_language,
    get_customer_orders,
    get_fulfillment_overview,
    orders_data_is_ready,
)
from .performance import ChatPerformance
from .repository import HandoffTicket, build_after_sales_repository
from .security import (
    RateLimiter,
    build_rate_limiter,
    configure_security_logger,
    create_role_session,
    generate_password_hash,
    get_role_session_subject,
    get_role_session_version,
    redact_sensitive_text,
    verify_password,
    verify_role_session,
    verify_totp_code,
)
from .settings import PROJECT_ROOT, Settings, load_settings
from .state import build_state_store


class HealthResponse(BaseModel):
    """浏览器和部署检查使用的最小响应格式。"""

    status: str
    service: str


class ReadinessResponse(HealthResponse):
    """部署平台使用的依赖文件就绪检查。"""

    checks: dict[str, bool]


FaqCategory = Literal["shipping", "shipping_fee", "returns", "fallback"]
ChatCategory = Literal[
    "shipping",
    "shipping_fee",
    "returns",
    "knowledge",
    "order_lookup",
    "logistics_lookup",
    "return_order_collection",
    "complaint_ticket",
    "human_handoff",
    "llm_consultation",
    "greeting",
    "fallback",
]
HandoffPriority = Literal["normal", "high"]


class FaqQuestion(BaseModel):
    """浏览器发送给固定 FAQ 的问题。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=500)
    session_id: str | None = Field(default=None, max_length=64)


class FaqResponse(BaseModel):
    """固定 FAQ 的回答与回答类别。"""

    answer: str
    category: FaqCategory
    language: Language


class SourceReference(BaseModel):
    """前端显示知识来源所需的最小信息。"""

    title: str
    section: str
    path: str
    source_url: str | None = None

    @model_serializer
    def serialize(self) -> dict[str, str]:
        result = {"title": self.title, "section": self.section, "path": self.path}
        if self.source_url:
            result["source_url"] = self.source_url
        return result


class ChatPerformanceResponse(BaseModel):
    """一轮聊天在服务端各阶段消耗的时间，单位为毫秒。"""

    intent_recognition_ms: float
    knowledge_retrieval_ms: float
    model_generation_ms: float
    tool_call_ms: float
    total_ms: float
    model_call_count: int
    tool_call_count: int


class ChatResponse(BaseModel):
    """统一聊天接口的回答；固定 FAQ 时 sources 为空。"""

    answer: str
    category: ChatCategory
    language: Language
    sources: list[SourceReference] = Field(default_factory=list)
    tool_calls: list[str] = Field(default_factory=list)
    session_state: str | None = None
    performance: ChatPerformanceResponse = Field(
        default_factory=lambda: ChatPerformanceResponse(
            intent_recognition_ms=0.0,
            knowledge_retrieval_ms=0.0,
            model_generation_ms=0.0,
            tool_call_ms=0.0,
            total_ms=0.0,
            model_call_count=0,
            tool_call_count=0,
        )
    )


class OrderQueryRequest(BaseModel):
    """用户在订单查询框输入的本地模拟订单号。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    order_number: str = Field(min_length=1, max_length=32)
    language: Language | None = None


class OrderStatusResponse(BaseModel):
    """订单状态、物流信息和下一步建议。"""

    order_number: str
    status: str
    logistics_provider: str
    tracking_number: str | None
    advice: str


class CustomerOrderResponse(OrderStatusResponse):
    """顾客订单清单中的订单归属，前端可据此选择对应商家服务。"""

    customer_username: str
    merchant_username: str


class FulfillmentItemResponse(BaseModel):
    """商家履约面板中的一行商品明细。"""

    order_number: str
    product_name: str
    quantity: int
    status: str


class MerchantOrderOverviewResponse(BaseModel):
    """按是否已有物流单号划分的商品履约清单。"""

    shipped_items: list[FulfillmentItemResponse]
    pending_items: list[FulfillmentItemResponse]


class MerchantProductResponse(BaseModel):
    """当前商家可管理的一条商品上架记录。"""

    product_id: str
    name: str
    description: str
    price_cents: int
    stock_quantity: int
    status: Literal["active", "archived"]
    created_at: str


class CreateMerchantProductRequest(BaseModel):
    """商家上架商品时提交的最小公开商品信息。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2_000)
    price_cents: int = Field(ge=1, le=100_000_000)
    stock_quantity: int = Field(ge=0, le=1_000_000)


class AdminSessionResponse(BaseModel):
    authenticated: bool
    role: Literal["admin"]


class AccountCredentialsRequest(BaseModel):
    """顾客和商家注册/登录共用的凭据格式。"""

    model_config = ConfigDict(str_strip_whitespace=False)

    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=12, max_length=256)
    role: AccountRole
    mfa_code: str | None = Field(default=None, min_length=6, max_length=8)


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False)

    current_password: str = Field(min_length=12, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class PasswordRecoveryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=2, max_length=64)


class PrivacyDeletionRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(default="", max_length=500)


class PasswordRecoveryResponse(BaseModel):
    accepted: bool
    message: str


class CustomerPrivacyExportResponse(BaseModel):
    username: str
    orders: list[CustomerOrderResponse]
    handoffs: list[dict[str, object]]


class AccountAuthResponse(BaseModel):
    authenticated: bool
    username: str
    role: AccountRole
    account_status: AccountStatus
    expires_in_seconds: int


class MerchantRegistrationResponse(BaseModel):
    username: str
    account_status: Literal["pending"]


class MerchantApprovalRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=2, max_length=64)


class MerchantAccountResponse(BaseModel):
    username: str
    account_status: Literal["pending", "active"]


class AccountAdminResponse(BaseModel):
    username: str
    role: AccountRole
    account_status: AccountStatus


class AccountStatusRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=2, max_length=64)
    account_status: Literal["active", "disabled"]


class HandoffTicketResponse(BaseModel):
    """管理员队列中的已脱敏人工服务单。"""

    ticket_id: str
    reason: str
    summary: str
    status: Literal["queued", "claimed", "completed", "cancelled", "expired"]
    assigned_agent: str | None = None
    merchant_username: str
    order_number: str
    created_at: str
    priority: HandoffPriority
    sla_due_at: str
    resolution_note: str = ""
    customer_rating: int | None = None


class ClaimHandoffRequest(BaseModel):
    """坐席领取队列时只提交显示名，不上传客户内容。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    agent_name: str | None = Field(default=None, min_length=1, max_length=64)


class CompleteHandoffRequest(BaseModel):
    """结束人工会话时核验处理坐席，防止其他已登录坐席误归档。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    agent_name: str | None = Field(default=None, min_length=1, max_length=64)
    resolution_note: str = Field(default="", max_length=500)


class RateHandoffRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    rating: int = Field(ge=1, le=5)
    feedback: str = Field(default="", max_length=500)


class ConversationMessageInput(BaseModel):
    """顾客发起转人工时提交的当前会话快照。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    sender_role: Literal["customer", "assistant"]
    content: str = Field(min_length=1, max_length=500)


class CreateCustomerHandoffRequest(BaseModel):
    """匿名顾客凭随机会话 ID 发起人工服务，不需要暴露真实身份资料。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    # Browser conversation metadata only; ownership comes from the signed account session.
    session_id: str | None = Field(default=None, min_length=8, max_length=64)
    order_number: str = Field(min_length=1, max_length=32)
    merchant_username: str = Field(min_length=2, max_length=64)
    language: Language
    priority: HandoffPriority = "normal"
    messages: list[ConversationMessageInput] = Field(default_factory=list, max_length=40)


class CustomerHandoffMessageRequest(BaseModel):
    """已被坐席接管的顾客可以继续发送的人工会话消息。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=500)


class MerchantHandoffMessageRequest(BaseModel):
    """商家坐席回复会话时，带上其领取工单时使用的显示名。"""

    model_config = ConfigDict(str_strip_whitespace=True)

    agent_name: str | None = Field(default=None, min_length=1, max_length=64)
    content: str = Field(min_length=1, max_length=500)


class HandoffMessageResponse(BaseModel):
    message_id: int
    sender_role: Literal["customer", "assistant", "merchant"]
    content: str
    created_at: str


class CustomerHandoffResponse(BaseModel):
    """顾客端可读取的最少信息，不泄露坐席队列摘要。"""

    ticket_id: str
    status: Literal["queued", "claimed", "completed", "cancelled", "expired"]
    assigned_agent: str | None = None
    merchant_username: str
    order_number: str
    priority: HandoffPriority
    sla_due_at: str
    messages: list[HandoffMessageResponse]
    resolution_note: str = ""
    customer_rating: int | None = None
    customer_feedback: str = ""


class AuditEventResponse(BaseModel):
    event_type: str
    actor_username: str
    subject: str
    detail: str
    created_at: str


@asynccontextmanager
async def lifespan(_: FastAPI):
    """生产环境缺少密钥时拒绝启动，而不是退化为匿名服务。"""

    settings.validate_for_startup()
    run_database_migrations(settings.database_url)
    bootstrap_initial_admin()
    try:
        yield
    finally:
        for resource in (account_repository, after_sales_repository, product_repository, rate_limiter, handoff_events):
            close = getattr(resource, "close", None)
            if close:
                close()


app = FastAPI(
    title="Cross-border Customer Service API",
    version="0.4.0",
    description="多角色账号、人工接管、履约看板与受控知识服务接口。",
    lifespan=lifespan,
)
settings: Settings = load_settings()
rate_limiter = build_rate_limiter(settings.redis_url)
security_logger = configure_security_logger()


def create_llm_client(settings: Settings):
    """构建按语言分层的模型路由；无模型配置时保持安全转人工。"""

    return build_model_router(settings)


after_sales_repository = build_after_sales_repository(settings.database_url)
account_repository = build_account_repository(settings.database_url)
product_repository = build_product_repository(settings.database_url)
handoff_events = HandoffEventBus(settings.redis_url)


def seed_demo_accounts() -> None:
    """Create predictable local demo identities without exposing an admin self-registration path."""

    if settings.is_production:
        return
    for username, role in (
        ("admin_demo", "admin"),
        ("merchant_nova", "merchant"),
        ("merchant_luna", "merchant"),
        ("customer_chen", "customer"),
        ("customer_liu", "customer"),
    ):
        account_repository.create(username, generate_password_hash("DemoPass!2026"), role, "active")


def bootstrap_initial_admin() -> None:
    """Create the documented initial production administrator exactly once.

    The database's case-insensitive unique key makes concurrent container
    startups safe.  Existing administrators are never overwritten by an
    environment variable; use the authenticated password-change flow instead.
    """

    if not settings.is_production:
        return
    username = settings.initial_admin_username
    password_hash = settings.admin_password_hash
    if not username or not password_hash:  # validate_for_startup already reports this clearly
        raise RuntimeError("生产环境缺少初始管理员配置。")
    try:
        existing = account_repository.get(username)
        if existing is None:
            created = account_repository.create(username, password_hash, "admin", "active")
            existing = created or account_repository.get(username)
        if existing is None or existing.role != "admin" or existing.status != "active":
            raise RuntimeError("INITIAL_ADMIN_USERNAME 必须对应一个启用的管理员账号。")
    except RuntimeError:
        raise
    except Exception as error:
        raise RuntimeError("无法初始化生产管理员账号。") from error


def publish_handoff_event(ticket: HandoffTicket) -> None:
    """Notify the relevant workspaces after a successfully persisted mutation."""

    if ticket.merchant_username and ticket.customer_username:
        handoff_events.publish(
            HandoffEvent(
                ticket_id=ticket.ticket_id,
                merchant_username=ticket.merchant_username,
                customer_username=ticket.customer_username,
            )
        )


seed_demo_accounts()
agent = CustomerServiceAgent(
    llm_client=create_llm_client(settings),
    intent_classifier=build_intent_classifier(settings),
    state_store=build_state_store(settings.redis_url, settings.redis_state_ttl_seconds),
    repository=after_sales_repository,
)
metrics = PrometheusMetrics()

PUBLIC_HEALTH_PATHS = {"/api/health", "/api/health/live", "/api/health/ready"}
API_KEY_PROTECTED_PATHS = {"/api/orders/query"}
ACCOUNT_AUTH_PATHS = {"/api/auth/register", "/api/auth/login"}

# 开发阶段只允许本地 Vite 前端访问后端；生产环境会改为真实网站域名。
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.allowed_origins),
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


def _client_identifier(request: Request) -> str:
    """默认只使用直连地址，不信任可伪造的 X-Forwarded-For 请求头。"""

    return request.client.host if request.client else "unknown-client"


def _metric_path(request: Request, fallback_path: str) -> str:
    """Use the route template, never a customer-controlled path parameter, as a metric label."""

    route = request.scope.get("route")
    template = getattr(route, "path", None)
    return template if isinstance(template, str) else fallback_path


@app.middleware("http")
async def apply_api_security_controls(request: Request, call_next):
    """对 API 加入限流、安全响应头和生产订单接口的服务间鉴权。"""

    path = request.url.path
    if (
        request.method != "OPTIONS"
        and path.startswith("/api")
        and path not in PUBLIC_HEALTH_PATHS
    ):
        is_admin_login = path == "/api/admin/login"
        is_account_auth = path in ACCOUNT_AUTH_PATHS
        limit = (
            settings.admin_login_rate_limit_per_minute
            if is_admin_login or is_account_auth
            else settings.api_rate_limit_per_minute
        )
        scope = "credential-auth" if is_admin_login or is_account_auth else "api"
        retry_after = rate_limiter.check(f"{scope}:{_client_identifier(request)}", limit)
        if retry_after is not None:
            security_logger.warning("rate_limit path=%s", path)
            metrics.observe_http(_metric_path(request, path), status.HTTP_429_TOO_MANY_REQUESTS)
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": {"code": "rate_limited", "message": "请求过于频繁，请稍后再试。"}},
                headers={"Retry-After": str(retry_after)},
            )

    if (
        request.method != "OPTIONS"
        and settings.is_production
        and path in API_KEY_PROTECTED_PATHS
    ):
        supplied_key = request.headers.get("X-API-Key", "")
        if not settings.api_auth_token or not hmac.compare_digest(
            supplied_key, settings.api_auth_token
        ):
            security_logger.warning("api_auth_failed path=%s", path)
            metrics.observe_http(_metric_path(request, path), status.HTTP_401_UNAUTHORIZED)
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"detail": {"code": "invalid_api_key", "message": "API 鉴权失败。"}},
            )

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    metrics.observe_http(_metric_path(request, path), response.status_code)
    return response


@app.exception_handler(RequestValidationError)
async def hide_invalid_request_values(_: Request, error: RequestValidationError) -> JSONResponse:
    """验证错误不回显原始输入，避免超长密码或敏感字段被再次传播。"""

    safe_errors = [
        {"loc": issue["loc"], "msg": issue["msg"], "type": issue["type"]}
        for issue in error.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": safe_errors},
    )


@app.get("/api/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """返回服务状态，供前端页面和自动化测试验证。"""

    return HealthResponse(status="ok", service="customer-service-api")


@app.get("/api/health/live", response_model=HealthResponse)
def get_liveness() -> HealthResponse:
    """仅表示进程仍可响应，供容器存活探针使用。"""

    return HealthResponse(status="ok", service="customer-service-api")


@app.get("/api/health/ready", response_model=ReadinessResponse)
def get_readiness() -> ReadinessResponse:
    """Check parsed data and configured backing services before accepting traffic."""

    checks = {
        "orders_data": orders_data_is_ready(),
        "knowledge_data": knowledge_data_is_ready(),
        "accounts_repository": account_repository.is_healthy(),
        "after_sales_repository": after_sales_repository.is_healthy(),
        "rate_limiter": rate_limiter.is_healthy(),
    }
    if not all(checks.values()):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "service_not_ready", "message": "服务依赖文件尚未就绪。"},
        )
    return ReadinessResponse(status="ok", service="customer-service-api", checks=checks)


def order_data_unavailable(error: OrdersDataUnavailableError) -> HTTPException:
    security_logger.error("orders_data_unavailable")
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={"code": "orders_data_unavailable", "message": "订单服务暂时不可用，请稍后重试。"},
    )


@app.post("/api/orders/query", response_model=OrderStatusResponse)
def query_order(request: OrderQueryRequest) -> OrderStatusResponse:
    """查询 data/orders.json 中的模拟订单，不会访问真实电商平台。"""

    try:
        order = (
            find_order_for_language(request.order_number, request.language)
            if request.language
            else find_order(request.order_number)
        )
    except InvalidOrderNumberError as error:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_order_number", "message": str(error)},
        ) from error
    except OrderNotFoundError as error:
        raise HTTPException(
            status_code=404,
            detail={"code": "order_not_found", "message": str(error)},
        ) from error
    except OrdersDataUnavailableError as error:
        raise order_data_unavailable(error) from error
    return OrderStatusResponse(**order)


def issue_account_session(
    response: Response,
    username: str,
    role: AccountRole,
    session_version: int = 1,
) -> AccountAuthResponse:
    """向已验证的顾客或商家发放签名会话，浏览器不接触密码或哈希。"""

    if not settings.admin_session_secret:
        security_logger.error("account_login_unavailable")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "account_login_unavailable", "message": "账号登录尚未完成安全配置。"},
        )
    token = create_role_session(
        settings.admin_session_secret,
        settings.admin_session_ttl_seconds,
        role,
        username,
        session_version,
    )
    response.set_cookie(
        key="service_session",
        value=token,
        max_age=settings.admin_session_ttl_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )
    return AccountAuthResponse(
        authenticated=True,
        username=username,
        role=role,
        account_status="active",
        expires_in_seconds=settings.admin_session_ttl_seconds,
    )


def get_active_account(
    username: str,
    role: AccountRole,
    session_version: int | None = None,
) -> ServiceAccount | None:
    """每次使用注册账号会话时复核账户状态，使管理员禁用即时生效。"""

    try:
        account = account_repository.get(username)
    except Exception:
        return None
    if not account or account.role != role or account.status != "active":
        return None
    if session_version is not None and account.session_version != session_version:
        return None
    return account


def get_session_account(request: Request, role: AccountRole) -> ServiceAccount | None:
    """Verify signature, role, account status and server-side session version."""

    token = request.cookies.get("service_session")
    username = get_role_session_subject(token, settings.admin_session_secret, role)
    version = get_role_session_version(token, settings.admin_session_secret, role)
    if not username or version is None:
        return None
    return get_active_account(username, role, version)


@app.post("/api/auth/register", response_model=AccountAuthResponse, status_code=status.HTTP_201_CREATED)
def register_account(payload: AccountCredentialsRequest, response: Response) -> AccountAuthResponse:
    """注册顾客或商家账号；只保存 scrypt 密码哈希。"""

    username = payload.username.strip()
    if payload.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "admin_registration_not_allowed", "message": "管理员账号由系统单独创建，不能在注册页申请。"},
        )
    if len(username) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "invalid_username", "message": "账号至少需要 2 个字符。"},
        )
    try:
        account_status: AccountStatus = "pending" if payload.role == "merchant" else "active"
        account = account_repository.create(
            username,
            generate_password_hash(payload.password),
            payload.role,
            account_status,
        )
    except Exception:
        security_logger.error("account_registration_unavailable")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "account_registration_unavailable", "message": "账号服务暂时不可用，请稍后重试。"},
        ) from None
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "account_exists", "message": "该账号已被注册，请直接登录。"},
        )
    security_logger.info("account_registered role=%s", account.role)
    record_audit_event("account_registered", account.username, account.username, account.role)
    metrics.observe_account("registered", account.role)
    if account.status == "pending":
        return AccountAuthResponse(
            authenticated=False,
            username=account.username,
            role=account.role,
            account_status="pending",
            expires_in_seconds=0,
        )
    return issue_account_session(response, account.username, account.role, account.session_version)


@app.post("/api/auth/login", response_model=AccountAuthResponse)
def login_account(payload: AccountCredentialsRequest, response: Response) -> AccountAuthResponse:
    """顾客和自注册商家使用其账号密码登录，不与系统管理员账号混用。"""

    try:
        account = account_repository.get(payload.username.strip())
    except Exception:
        security_logger.error("account_login_unavailable")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "account_login_unavailable", "message": "账号服务暂时不可用，请稍后重试。"},
        ) from None
    if (
        account is None
        or account.role != payload.role
        or not verify_password(payload.password, account.password_hash)
        or (account.role == "admin" and not verify_totp_code(settings.admin_mfa_secret, payload.mfa_code))
    ):
        security_logger.warning("account_login_failed role=%s", payload.role)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": "账号、身份或密码不正确。"},
        )
    if account.status == "pending":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "merchant_pending_approval", "message": "商家账号正在等待管理员审核。"},
        )
    if account.status == "disabled":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "account_disabled", "message": "该账号已被管理员停用。"},
        )
    security_logger.info("account_login_succeeded role=%s", account.role)
    record_audit_event("account_logged_in", account.username, account.username, account.role)
    metrics.observe_account("logged_in", account.role)
    return issue_account_session(response, account.username, account.role, account.session_version)


@app.post("/api/auth/password", status_code=status.HTTP_204_NO_CONTENT)
def change_account_password(payload: ChangePasswordRequest, request: Request, response: Response) -> Response:
    """Change a password and revoke every existing device session immediately."""

    account = None
    for role in ("customer", "merchant", "admin"):
        account = get_session_account(request, role)
        if account:
            break
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "account_auth_required", "message": "需要账号登录。"},
        )
    if not verify_password(payload.current_password, account.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "invalid_credentials", "message": "当前密码不正确。"},
        )
    account_repository.update_password(account.username, generate_password_hash(payload.new_password))
    response.delete_cookie(key="service_session", path="/", samesite="strict")
    response.status_code = status.HTTP_204_NO_CONTENT
    security_logger.info("account_password_changed role=%s", account.role)
    record_audit_event("account_password_changed", account.username, account.username)
    return response


@app.post("/api/auth/password-recovery", response_model=PasswordRecoveryResponse, status_code=status.HTTP_202_ACCEPTED)
def request_password_recovery(payload: PasswordRecoveryRequest) -> PasswordRecoveryResponse:
    """Non-enumerating recovery intake; delivery is delegated to the configured IdP."""

    # This demo intentionally does not issue a reset token because it has no
    # verified email/phone channel.  The audit entry is safe and allows an
    # operator/identity provider integration to process the request.
    record_audit_event("password_recovery_requested", "anonymous", payload.username)
    return PasswordRecoveryResponse(
        accepted=True,
        message="If a verified recovery channel exists for this account, reset instructions will be sent.",
    )


@app.get("/api/auth/mfa-status")
def get_mfa_status(request: Request) -> dict[str, bool]:
    account = get_session_account(request, "admin")
    if not account:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail={"code": "admin_auth_required", "message": "需要管理员登录。"})
    return {"totp_enforced": bool(settings.admin_mfa_secret)}


@app.post("/api/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_account(request: Request, response: Response) -> Response:
    """Invalidate the server-side session generation before clearing the cookie."""

    for role in ("customer", "merchant", "admin"):
        account = get_session_account(request, role)
        if account:
            account_repository.revoke_sessions(account.username)
            record_audit_event("account_logged_out", account.username, account.username)
            break

    response.delete_cookie(key="service_session", path="/", samesite="strict")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@app.get("/api/auth/session", response_model=AccountAuthResponse)
def get_account_session(request: Request) -> AccountAuthResponse:
    """页面刷新后恢复已验证的顾客或商家注册账号。"""

    token = request.cookies.get("service_session")
    for role in ("customer", "merchant", "admin"):
        account = get_session_account(request, role)
        if account:
            return AccountAuthResponse(
                authenticated=True,
                username=account.username,
                role=role,
                account_status="active",
                expires_in_seconds=settings.admin_session_ttl_seconds,
            )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "account_auth_required", "message": "需要账号登录。"},
    )


def handoff_message_response(message) -> HandoffMessageResponse:
    return HandoffMessageResponse(
        message_id=message.message_id,
        sender_role=message.sender_role,
        content=message.content,
        created_at=message.created_at,
    )


def customer_handoff_response(ticket: HandoffTicket) -> CustomerHandoffResponse:
    return CustomerHandoffResponse(
        ticket_id=ticket.ticket_id,
        status=ticket.status,
        assigned_agent=ticket.assigned_agent,
        merchant_username=ticket.merchant_username,
        order_number=ticket.order_number,
        priority=ticket.priority,
        sla_due_at=ticket.sla_due_at,
        resolution_note=ticket.resolution_note,
        customer_rating=ticket.customer_rating,
        customer_feedback=ticket.customer_feedback,
        messages=[
            handoff_message_response(message)
            for message in after_sales_repository.list_handoff_messages(ticket.ticket_id)
        ],
    )


def record_audit_event(event_type: str, actor_username: str, subject: str, detail: str = "") -> None:
    """Audit failures must not interrupt customer service, but remain observable."""

    try:
        after_sales_repository.record_audit_event(event_type, actor_username, subject, detail)
    except Exception:
        security_logger.error("audit_event_unavailable event=%s", event_type)


def require_customer_handoff(ticket_id: str, username: str) -> HandoffTicket:
    """按顾客账号校验人工会话归属，使顾客换设备或重新登录后仍可继续服务。"""

    ticket = after_sales_repository.get_handoff(ticket_id.upper())
    if (
        ticket is None
        or ticket.customer_username.casefold() != username.casefold()
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "handoff_not_found", "message": "未找到该人工服务会话。"},
        )
    return ticket


@app.post("/api/customer/handoffs", response_model=CustomerHandoffResponse, status_code=status.HTTP_201_CREATED)
def create_customer_handoff(
    request: CreateCustomerHandoffRequest,
    http_request: Request,
) -> CustomerHandoffResponse:
    """顾客主动转人工，并将当前脱敏会话快照挂入待领取队列。"""

    username = require_customer_session(http_request)
    try:
        order = find_order_for_customer(request.order_number, username)
    except InvalidOrderNumberError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "invalid_order_number", "message": str(error)},
        ) from error
    except (OrderNotFoundError, OrderAccessDeniedError) as error:
        # Return the same result for a missing and a foreign order, so callers
        # cannot use the handoff endpoint to enumerate other customers' orders.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "order_not_found", "message": "未找到可用于人工服务的订单。"},
        ) from error
    except OrdersDataUnavailableError as error:
        raise order_data_unavailable(error) from error
    merchant = get_active_account(request.merchant_username, "merchant")
    if merchant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "merchant_not_found", "message": "未找到可用的目标商家。"},
        )
    if order.get("merchant_username", "").casefold() != merchant.username.casefold():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "merchant_order_mismatch", "message": "该订单不属于所选商家。"},
        )
    ticket_id = after_sales_repository.create_handoff(
        "customer_request",
        "顾客主动申请人工服务",
        request.session_id or "",
        username,
        request.priority,
        merchant.username,
        order["order_number"],
    )
    metrics.observe_handoff("created")
    record_audit_event("handoff_created", username, ticket_id, order["order_number"])
    for message in request.messages:
        after_sales_repository.add_handoff_message(
            ticket_id,
            message.sender_role,
            redact_sensitive_text(message.content),
        )
    ticket = after_sales_repository.get_handoff(ticket_id)
    if ticket is None:  # pragma: no cover - 仓储实现违约时的安全兜底
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "handoff_unavailable", "message": "人工服务暂时不可用，请稍后重试。"},
        )
    publish_handoff_event(ticket)
    return customer_handoff_response(ticket)


@app.get("/api/customer/handoffs", response_model=list[CustomerHandoffResponse])
def list_customer_handoffs(request: Request, limit: int = 50, offset: int = 0) -> list[CustomerHandoffResponse]:
    """恢复当前顾客账号的人工服务单，包含已归档记录，供重新登录后继续处理。"""

    username = require_customer_session(request)
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)
    for ticket in after_sales_repository.expire_overdue_handoffs():
        publish_handoff_event(ticket)
    return [
        customer_handoff_response(ticket)
        for ticket in after_sales_repository.list_handoffs(customer_username=username, limit=limit, offset=offset)
    ]


@app.get("/api/customer/privacy/export", response_model=CustomerPrivacyExportResponse)
def export_customer_privacy_data(request: Request) -> CustomerPrivacyExportResponse:
    """Return the authenticated customer's portable profile data only."""

    username = require_customer_session(request)
    handoffs = [
        customer_handoff_response(ticket)
        for ticket in after_sales_repository.list_handoffs(customer_username=username, limit=100, offset=0)
    ]
    record_audit_event("privacy_exported", username, username)
    try:
        orders = [CustomerOrderResponse(**order) for order in get_customer_orders(username)]
    except OrdersDataUnavailableError as error:
        raise order_data_unavailable(error) from error
    return CustomerPrivacyExportResponse(username=username, orders=orders, handoffs=[handoff.model_dump(mode="json") for handoff in handoffs])


@app.post("/api/customer/privacy/deletion-request", status_code=status.HTTP_202_ACCEPTED)
def request_customer_data_deletion(payload: PrivacyDeletionRequest, request: Request) -> dict[str, str]:
    """Record, rather than immediately erase, a regulated deletion request."""

    username = require_customer_session(request)
    request_id = after_sales_repository.create_privacy_request(username)
    record_audit_event("privacy_deletion_requested", username, request_id, redact_sensitive_text(payload.reason))
    return {"request_id": request_id, "status": "pending_review"}


@app.get("/api/customer/handoffs/{ticket_id}", response_model=CustomerHandoffResponse)
def get_customer_handoff(ticket_id: str, request: Request, session_id: str | None = None) -> CustomerHandoffResponse:
    """顾客轮询人工会话的领取状态与坐席回复。"""

    return customer_handoff_response(
        require_customer_handoff(ticket_id, require_customer_session(request))
    )


@app.post("/api/customer/handoffs/{ticket_id}/messages", response_model=HandoffMessageResponse)
def add_customer_handoff_message(
    ticket_id: str,
    request: CustomerHandoffMessageRequest,
    http_request: Request,
) -> HandoffMessageResponse:
    """仅当有商家领取后，顾客才能继续在同一会话中与人工坐席沟通。"""

    ticket = require_customer_handoff(
        ticket_id,
        require_customer_session(http_request),
    )
    if ticket.status != "claimed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "handoff_not_claimed", "message": "会话尚未被人工客服领取。"},
        )
    message = after_sales_repository.add_handoff_message(
        ticket.ticket_id,
        "customer",
        redact_sensitive_text(request.content),
    )
    if message is None:  # pragma: no cover - 仓储实现违约时的安全兜底
        raise HTTPException(status_code=404, detail={"code": "handoff_not_found", "message": "未找到该人工服务会话。"})
    publish_handoff_event(ticket)
    return handoff_message_response(message)


@app.post("/api/customer/handoffs/{ticket_id}/cancel", response_model=CustomerHandoffResponse)
def cancel_customer_handoff(ticket_id: str, request: Request) -> CustomerHandoffResponse:
    username = require_customer_session(request)
    ticket = after_sales_repository.cancel_handoff(ticket_id.upper(), username)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "handoff_cannot_cancel", "message": "该人工服务单无法取消。"})
    record_audit_event("handoff_cancelled", username, ticket.ticket_id)
    metrics.observe_handoff("cancelled")
    publish_handoff_event(ticket)
    return customer_handoff_response(ticket)


@app.post("/api/customer/handoffs/{ticket_id}/rating", response_model=CustomerHandoffResponse)
def rate_customer_handoff(ticket_id: str, payload: RateHandoffRequest, request: Request) -> CustomerHandoffResponse:
    username = require_customer_session(request)
    ticket = after_sales_repository.rate_handoff(ticket_id.upper(), username, payload.rating, redact_sensitive_text(payload.feedback))
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "handoff_cannot_rate", "message": "只能评价已完成的本人服务单。"})
    record_audit_event("handoff_rated", username, ticket.ticket_id, str(payload.rating))
    metrics.observe_handoff("rated")
    publish_handoff_event(ticket)
    return customer_handoff_response(ticket)


@app.get("/api/admin/session", response_model=AdminSessionResponse)
def get_admin_session(request: Request) -> AdminSessionResponse:
    """供管理后台在进入受保护页面前检查 HttpOnly 会话。"""

    acting_admin = require_admin_session(request)
    return AdminSessionResponse(authenticated=True, role="admin")


def require_admin_session(request: Request) -> ServiceAccount:
    """复用签名 Cookie 的服务端校验，管理员队列绝不开放给公开聊天接口。"""

    account = get_session_account(request, "admin")
    if account:
        return account
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "admin_auth_required", "message": "需要管理员登录。"},
    )


@dataclass(frozen=True)
class MerchantPrincipal:
    agent_name: str


def require_merchant_session(request: Request) -> MerchantPrincipal:
    """商家接口从验签会话取得坐席身份，不能信任浏览器提交的显示名。"""

    account = get_session_account(request, "merchant")
    if account:
        return MerchantPrincipal(agent_name=account.username)
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "merchant_auth_required", "message": "需要商家账号登录。"},
    )


def agent_name_from_session(principal: MerchantPrincipal, requested_name: str | None) -> str:
    """注册商家只能以签名会话中的本人身份处理工单；旧管理员保留显示名。"""

    if requested_name and requested_name != principal.agent_name:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "agent_identity_mismatch", "message": "坐席身份必须与当前登录账号一致。"},
        )
    return principal.agent_name


def require_customer_session(request: Request) -> str:
    """人工会话必须绑定到已登录顾客账号，随机会话 ID 仅用于区分浏览器会话。"""

    account = get_session_account(request, "customer")
    if not account:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "customer_auth_required", "message": "需要顾客账号登录。"},
        )
    return account.username


@app.post("/api/customer/orders/query", response_model=OrderStatusResponse)
def query_customer_order(request: OrderQueryRequest, http_request: Request) -> OrderStatusResponse:
    """Query an order only when it belongs to the authenticated customer."""

    try:
        order = find_order_for_customer(
            request.order_number,
            require_customer_session(http_request),
            request.language,
        )
    except InvalidOrderNumberError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "invalid_order_number", "message": str(error)},
        ) from error
    except (OrderNotFoundError, OrderAccessDeniedError) as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "order_not_found", "message": str(error)},
        ) from error
    except OrdersDataUnavailableError as error:
        raise order_data_unavailable(error) from error
    return OrderStatusResponse(**order)


@app.get("/api/customer/orders", response_model=list[CustomerOrderResponse])
def list_customer_orders(request: Request, language: Language | None = None) -> list[CustomerOrderResponse]:
    """Return only the authenticated customer's orders and their merchant targets."""

    username = require_customer_session(request)
    try:
        return [CustomerOrderResponse(**order) for order in get_customer_orders(username, language)]
    except OrdersDataUnavailableError as error:
        raise order_data_unavailable(error) from error


def merchant_account_response(account: ServiceAccount) -> MerchantAccountResponse:
    return MerchantAccountResponse(username=account.username, account_status=account.status)


@app.get("/api/admin/merchants/pending", response_model=list[MerchantAccountResponse])
def list_pending_merchants(request: Request) -> list[MerchantAccountResponse]:
    """仅系统管理员可查看和审核自注册商家，普通商家不能自行激活。"""

    require_admin_session(request)
    return [merchant_account_response(account) for account in account_repository.list_pending_merchants()]


@app.post("/api/admin/merchants/approve", response_model=MerchantAccountResponse)
def approve_merchant(payload: MerchantApprovalRequest, request: Request) -> MerchantAccountResponse:
    """管理员批准待审核商家后，该账号才可登录商家工作台。"""

    acting_admin = require_admin_session(request)
    account = account_repository.approve_merchant(payload.username)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "pending_merchant_not_found", "message": "未找到待审核商家账号。"},
        )
    security_logger.info("merchant_approved")
    record_audit_event("merchant_approved", acting_admin.username, account.username)
    return merchant_account_response(account)


def account_admin_response(account: ServiceAccount) -> AccountAdminResponse:
    return AccountAdminResponse(
        username=account.username,
        role=account.role,
        account_status=account.status,
    )


@app.get("/api/admin/accounts", response_model=list[AccountAdminResponse])
def list_accounts(request: Request) -> list[AccountAdminResponse]:
    """管理员可查看账号角色与状态，不会返回密码哈希或会话信息。"""

    require_admin_session(request)
    return [account_admin_response(account) for account in account_repository.list_accounts()]


@app.post("/api/admin/accounts/status", response_model=AccountAdminResponse)
def update_account_status(payload: AccountStatusRequest, request: Request) -> AccountAdminResponse:
    """停用或恢复账号；注册账号的后续请求会立即重新校验该状态。"""

    acting_admin = require_admin_session(request)
    target = account_repository.get(payload.username)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "account_not_found", "message": "未找到该账号。"},
        )
    if payload.account_status == "disabled" and target.role == "admin":
        active_admins = [
            account
            for account in account_repository.list_accounts()
            if account.role == "admin" and account.status == "active"
        ]
        if len(active_admins) <= 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "last_admin_protected", "message": "系统至少需要保留一个启用的管理员账号。"},
            )
    account = account_repository.set_status(payload.username, payload.account_status)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "account_not_found", "message": "未找到该账号。"},
        )
    security_logger.info("account_status_updated actor=%s role=%s status=%s", acting_admin.username, account.role, account.status)
    record_audit_event("account_status_updated", acting_admin.username, account.username, account.status)
    metrics.observe_account("status_updated", account.role)
    return account_admin_response(account)


def handoff_ticket_response(ticket: HandoffTicket) -> HandoffTicketResponse:
    return HandoffTicketResponse(
        ticket_id=ticket.ticket_id,
        reason=ticket.reason,
        summary=ticket.summary,
        status=ticket.status,
        assigned_agent=ticket.assigned_agent,
        merchant_username=ticket.merchant_username,
        order_number=ticket.order_number,
        created_at=ticket.created_at,
        priority=ticket.priority,
        sla_due_at=ticket.sla_due_at,
        resolution_note=ticket.resolution_note,
        customer_rating=ticket.customer_rating,
    )


@app.get("/api/admin/handoffs", response_model=list[HandoffTicketResponse])
def list_handoffs(request: Request, limit: int = 50, offset: int = 0) -> list[HandoffTicketResponse]:
    """供已登录的人工坐席获取等待领取的转人工队列。"""

    principal = require_merchant_session(request)
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)
    expired = after_sales_repository.expire_overdue_handoffs()
    for ticket in expired:
        record_audit_event("handoff_expired", "system", ticket.ticket_id)
        metrics.observe_handoff("expired")
        publish_handoff_event(ticket)
    return [
        handoff_ticket_response(ticket)
        for ticket in after_sales_repository.list_handoffs(principal.agent_name, limit=limit, offset=offset)
    ]


@app.get("/api/admin/orders/overview", response_model=MerchantOrderOverviewResponse)
def get_merchant_order_overview(request: Request) -> MerchantOrderOverviewResponse:
    """商家端查看已发货与待发货商品及对应数量。"""

    principal = require_merchant_session(request)
    try:
        return MerchantOrderOverviewResponse(**get_fulfillment_overview(principal.agent_name))
    except OrdersDataUnavailableError as error:
        raise order_data_unavailable(error) from error


def merchant_product_response(product: MerchantProduct) -> MerchantProductResponse:
    """Do not expose the owner field: every product response is scoped to the session merchant."""

    return MerchantProductResponse(
        product_id=product.product_id,
        name=product.name,
        description=product.description,
        price_cents=product.price_cents,
        stock_quantity=product.stock_quantity,
        status=product.status,  # type: ignore[arg-type]
        created_at=product.created_at,
    )


@app.get("/api/merchant/products", response_model=list[MerchantProductResponse])
def list_merchant_products(request: Request, limit: int = 50, offset: int = 0) -> list[MerchantProductResponse]:
    """List only the authenticated merchant's listings, newest first."""

    principal = require_merchant_session(request)
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)
    try:
        products = product_repository.list_products(principal.agent_name, limit=limit, offset=offset)
    except Exception:
        security_logger.error("merchant_product_list_unavailable")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "merchant_product_list_unavailable", "message": "商品列表暂时不可用，请稍后重试。"},
        ) from None
    return [merchant_product_response(product) for product in products]


@app.post(
    "/api/merchant/products",
    response_model=MerchantProductResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_merchant_product(payload: CreateMerchantProductRequest, request: Request) -> MerchantProductResponse:
    """Publish a product under the signed-in merchant; ownership never comes from request JSON."""

    principal = require_merchant_session(request)
    try:
        product = product_repository.create_product(
            principal.agent_name,
            payload.name,
            payload.description,
            payload.price_cents,
            payload.stock_quantity,
        )
    except Exception:
        security_logger.error("merchant_product_create_unavailable")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "merchant_product_create_unavailable", "message": "商品暂时无法上架，请稍后重试。"},
        ) from None
    security_logger.info("merchant_product_created")
    record_audit_event("merchant_product_created", principal.agent_name, product.product_id, f"stock={product.stock_quantity}")
    return merchant_product_response(product)


@app.post("/api/admin/handoffs/{ticket_id}/claim", response_model=HandoffTicketResponse)
def claim_handoff(
    ticket_id: str,
    payload: ClaimHandoffRequest,
    request: Request,
) -> HandoffTicketResponse:
    """原子领取待处理工单；已被其他坐席领取时返回冲突。"""

    principal = require_merchant_session(request)
    agent_name = agent_name_from_session(principal, payload.agent_name)
    ticket = after_sales_repository.claim_handoff(ticket_id.upper(), agent_name, principal.agent_name)
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "handoff_not_available", "message": "该人工服务单不存在或已被领取。"},
        )
    metrics.observe_handoff("claimed")
    record_audit_event("handoff_claimed", agent_name, ticket.ticket_id)
    publish_handoff_event(ticket)
    return handoff_ticket_response(ticket)


def require_claimed_ticket_for_agent(ticket_id: str, agent_name: str) -> HandoffTicket:
    """校验当前商家只操作自己已认领、尚未归档的人工会话。"""

    ticket = after_sales_repository.get_handoff(ticket_id.upper())
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "handoff_not_found", "message": "未找到该人工服务单。"},
        )
    if (
        ticket.merchant_username.casefold() != agent_name.casefold()
        or ticket.status != "claimed"
        or ticket.assigned_agent != agent_name
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "handoff_not_owned", "message": "该会话未由当前商家认领或已归档。"},
        )
    return ticket


@app.get("/api/admin/handoffs/{ticket_id}/messages", response_model=list[HandoffMessageResponse])
def list_admin_handoff_messages(ticket_id: str, request: Request) -> list[HandoffMessageResponse]:
    """商家查看队列中的会话快照或已处理会话的归档记录。"""

    principal = require_merchant_session(request)
    ticket = after_sales_repository.get_handoff(ticket_id.upper())
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "handoff_not_found", "message": "未找到该人工服务单。"},
        )
    if ticket.merchant_username.casefold() != principal.agent_name.casefold():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "handoff_not_found", "message": "未找到该人工服务单。"},
        )
    return [
        handoff_message_response(message)
        for message in after_sales_repository.list_handoff_messages(ticket.ticket_id)
    ]


@app.post("/api/admin/handoffs/{ticket_id}/messages", response_model=HandoffMessageResponse)
def add_merchant_handoff_message(
    ticket_id: str,
    payload: MerchantHandoffMessageRequest,
    request: Request,
) -> HandoffMessageResponse:
    """由领取人发送人工回复，回复写入同一会话并在顾客端轮询可见。"""

    principal = require_merchant_session(request)
    agent_name = agent_name_from_session(principal, payload.agent_name)
    ticket = require_claimed_ticket_for_agent(ticket_id, agent_name)
    message = after_sales_repository.add_handoff_message(
        ticket.ticket_id,
        "merchant",
        redact_sensitive_text(payload.content),
    )
    if message is None:  # pragma: no cover - 仓储实现违约时的安全兜底
        raise HTTPException(status_code=404, detail={"code": "handoff_not_found", "message": "未找到该人工服务单。"})
    record_audit_event("handoff_replied", agent_name, ticket.ticket_id)
    publish_handoff_event(ticket)
    return handoff_message_response(message)


@app.post("/api/admin/handoffs/{ticket_id}/complete", response_model=HandoffTicketResponse)
def complete_handoff(
    ticket_id: str,
    payload: CompleteHandoffRequest,
    request: Request,
) -> HandoffTicketResponse:
    """处理完成后关闭会话；记录保留在 completed 队列作为归档。"""

    principal = require_merchant_session(request)
    agent_name = agent_name_from_session(principal, payload.agent_name)
    ticket = after_sales_repository.complete_handoff(ticket_id.upper(), agent_name, redact_sensitive_text(payload.resolution_note))
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "handoff_not_owned", "message": "该会话未由当前商家认领或已归档。"},
        )
    metrics.observe_handoff("completed")
    record_audit_event("handoff_completed", agent_name, ticket.ticket_id)
    publish_handoff_event(ticket)
    return handoff_ticket_response(ticket)


@app.post("/api/admin/handoffs/{ticket_id}/release", response_model=HandoffTicketResponse)
def release_handoff(ticket_id: str, request: Request) -> HandoffTicketResponse:
    principal = require_merchant_session(request)
    ticket = after_sales_repository.release_handoff(ticket_id.upper(), principal.agent_name, principal.agent_name)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "handoff_not_owned", "message": "只能释放由当前商家认领的处理中会话。"})
    record_audit_event("handoff_released", principal.agent_name, ticket.ticket_id)
    metrics.observe_handoff("released")
    publish_handoff_event(ticket)
    return handoff_ticket_response(ticket)


@app.get("/api/admin/audit-events", response_model=list[AuditEventResponse])
def list_audit_events(request: Request, limit: int = 100, offset: int = 0) -> list[AuditEventResponse]:
    require_admin_session(request)
    limit = min(max(limit, 1), 200)
    offset = max(offset, 0)
    return [AuditEventResponse(**event) for event in after_sales_repository.list_audit_events(limit, offset)]


FAQ_ANSWERS: dict[FaqCategory, dict[Language, str]] = {
    "shipping": {
        "zh": "我们通常会在 1–2 个工作日内发货；配送通常需要 5–10 个工作日。实际时效以物流信息为准。",
        "en": "We usually dispatch within 1–2 business days. Delivery normally takes 5–10 business days. Please refer to tracking for the final timing.",
        "ar": "نقوم عادةً بالشحن خلال يوم إلى يومي عمل، ويستغرق التوصيل عادةً من 5 إلى 10 أيام عمل. يرجى الرجوع إلى التتبع للمدة النهائية.",
    },
    "shipping_fee": {
        "zh": "订单满 59 美元可免运费；未满时，具体运费会在结账页面显示。",
        "en": "Orders over $59 qualify for free shipping. For other orders, the exact shipping cost is shown at checkout.",
        "ar": "الطلبات التي تتجاوز 59 دولارًا مؤهلة للشحن المجاني. تظهر تكلفة الشحن الدقيقة عند إتمام الدفع.",
    },
    "returns": {
        "zh": "商品签收后 30 天内可以申请退货；商品需要保持未使用且包装完整。",
        "en": "You can request a return within 30 days of delivery. The item must be unused and in its original packaging.",
        "ar": "يمكنك طلب الإرجاع خلال 30 يومًا من الاستلام. يجب أن يكون المنتج غير مستخدم وفي عبوته الأصلية.",
    },
    "fallback": {
        "zh": "抱歉，我目前只能回答配送、运费和退货政策问题。你可以换一种问法，例如“配送需要多久？”",
        "en": "Sorry, I can currently answer only shipping, shipping-cost, and return-policy questions. Try asking, “How long does shipping take?”",
        "ar": "عذرًا، يمكنني حاليًا الإجابة عن الشحن وتكلفة الشحن وسياسة الإرجاع فقط.",
    },
}

# 这是刻意保持简单的第一版规则：不使用模型、外部服务或数据存储。
FAQ_KEYWORDS: tuple[tuple[FaqCategory, tuple[str, ...]], ...] = (
    (
        "shipping_fee",
        (
            "运费",
            "邮费",
            "包邮",
            "免邮",
            "shipping fee",
            "shipping cost",
            "delivery fee",
            "free shipping",
            "postage",
            "رسوم الشحن",
            "شحن مجاني",
        ),
    ),
    (
        "returns",
        ("退货", "退款", "换货", "售后", "return", "refund", "exchange", "إرجاع", "استرجاع", "استبدال"),
    ),
    (
        "shipping",
        (
            "配送", "物流", "发货", "到货", "配送时效", "物流时效",
            "how long", "delivery time", "arrival time", "tracking",
            "الشحن", "التوصيل", "التتبع",
        ),
    ),
)

# 比“发货”“配送”更具体的意图需要优先查资料，避免被通用配送 FAQ 截获。
KNOWLEDGE_FIRST_PHRASES = (
    "收货地址", "修改地址", "配送到", "寄到", "shipping address", "عنوان الشحن", "تغيير العنوان",
    "ألمانيا", "وجهات الشحن", "يمكن الشحن",
    "保质期", "保修", "质保", "warranty", "guarantee", "مدة الضمان", "الضمان",
)
SPECIFIC_PRODUCT_TERMS = (
    "手机", "智能手机", "phone", "smartphone", "mobile phone", "هاتف", "هاتف ذكي",
    "保温杯", "tumbler", "charger", "充电器", "شاحن", "كوب",
    "iphone", "galaxy s25", "macbook", "thinkpad",
)
PRODUCT_COMMERCIAL_POLICY_TERMS = (
    "保质期", "保修", "质保", "退货", "退款",
    "warranty", "guarantee", "return", "refund",
    "الضمان", "الإرجاع", "استرجاع",
)


def find_faq_category(question: str) -> FaqCategory:
    """用可审查的关键词规则选择一个固定 FAQ 类别。"""

    normalized_question = question.casefold()

    for category, keywords in FAQ_KEYWORDS:
        if any(keyword in normalized_question for keyword in keywords):
            return category

    return "fallback"


def should_prefer_knowledge(question: str) -> bool:
    """判断问题是否包含应优先由店铺资料回答的具体意图。"""

    normalized_question = question.casefold()
    return any(phrase in normalized_question for phrase in KNOWLEDGE_FIRST_PHRASES)


def has_verified_product_reference(question: str, matches: list[KnowledgeMatch]) -> bool:
    """A named product needs evidence in the cited title or section, not just a generic policy.

    This prevents a phrase such as ``phone warranty`` from being answered by a
    general warranty rule when the knowledge base has no phone entry.
    """

    def contains_product_term(text: str, term: str) -> bool:
        normalized_text = text.casefold()
        # ASCII terms need word boundaries: ``iPhone`` must not accidentally
        # satisfy the generic term ``phone``.
        if re.fullmatch(r"[a-z0-9 ]+", term):
            return bool(
                re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", normalized_text)
            )
        return term in normalized_text

    normalized_question = question.casefold()
    requested_products = [
        term for term in SPECIFIC_PRODUCT_TERMS if contains_product_term(normalized_question, term)
    ]
    if not requested_products:
        return True
    # Official specifications do not establish the commercial terms of an
    # individual cross-border order.  Keep model-level warranty, return, and
    # refund questions on the human-support path unless a dedicated, approved
    # commercial-policy record is added in the future.
    if any(term in normalized_question for term in PRODUCT_COMMERCIAL_POLICY_TERMS):
        return False
    return any(
        any(
            contains_product_term(f"{match.chunk.title} {match.chunk.section}", term)
            for term in requested_products
        )
        for match in matches
    )


@app.post("/api/faq", response_model=FaqResponse)
def answer_faq(request: FaqQuestion) -> FaqResponse:
    """根据固定关键词返回 FAQ；不会调用大模型或读写任何数据。"""

    language = detect_language(request.question)
    category = find_faq_category(request.question)

    return FaqResponse(
        answer=FAQ_ANSWERS[category][language],
        category=category,
        language=language,
    )


def format_knowledge_answer(matches: list[KnowledgeMatch], language: Language) -> str:
    """直接组织命中文件的原文摘要，不做模型生成或事实补充。"""

    if language == "zh":
        excerpts = [
            f"《{match.chunk.title}》的“{match.chunk.section}”：{match.chunk.content}"
            for match in matches
        ]
        return f"根据知识库，{'；'.join(excerpts)}"

    if language == "ar":
        excerpts = [
            f"من «{match.chunk.title}»، قسم «{match.chunk.section}»: {match.chunk.content}"
            for match in matches
        ]
        return f"بحسب قاعدة المعرفة: {'؛ '.join(excerpts)}"

    excerpts = [
        f'“{match.chunk.section}” in {match.chunk.title}: {match.chunk.content}'
        for match in matches
    ]
    return f"According to the knowledge base, {'; '.join(excerpts)}"


def chat_response_from_agent_action(action: AgentAction, language: Language) -> ChatResponse:
    """将规则 Agent 的工具结果转换为统一聊天接口响应。"""

    return ChatResponse(
        answer=action.answer,
        category=action.category,
        language=language,
        tool_calls=action.tool_calls,
        session_state=action.session_state,
    )


def finalize_chat_response(
    response: ChatResponse,
    performance: ChatPerformance,
    started_at: float,
) -> ChatResponse:
    """在返回前写入当前轮的总耗时和各分段耗时。"""

    performance.total_ms = (perf_counter() - started_at) * 1000
    response.performance = ChatPerformanceResponse(**performance.as_response())
    metrics.observe_chat(response.category, performance)
    return response


@app.post("/api/chat", response_model=ChatResponse)
def answer_chat(request: FaqQuestion) -> ChatResponse:
    """先执行安全与业务规则，再进行知识检索或安全拒答。"""

    started_at = perf_counter()
    performance = ChatPerformance()
    language = detect_language(request.question)

    high_confidence_started_at = perf_counter()
    tool_time_before_high_confidence = performance.tool_call_ms
    model_time_before_high_confidence = performance.model_generation_ms
    high_confidence_action = agent.handle_high_confidence(
        request.question,
        language,
        request.session_id,
        performance,
    )
    high_confidence_elapsed_ms = (perf_counter() - high_confidence_started_at) * 1000
    performance.intent_recognition_ms += max(
        0.0,
        high_confidence_elapsed_ms
        - (performance.tool_call_ms - tool_time_before_high_confidence)
        - (performance.model_generation_ms - model_time_before_high_confidence),
    )
    if high_confidence_action:
        return finalize_chat_response(
            chat_response_from_agent_action(high_confidence_action, language),
            performance,
            started_at,
        )

    knowledge_retrieval_started_at = perf_counter()
    try:
        matches = search_knowledge(request.question, language=language, limit=1)
    except KnowledgeDataUnavailableError:
        # Do not guess from a damaged or incorrectly encoded source corpus.
        return finalize_chat_response(
            chat_response_from_agent_action(
                agent.handle_knowledge_miss(
                    language,
                    performance,
                    question=request.question,
                    session_id=request.session_id,
                ),
                language,
            ),
            performance,
            started_at,
        )
    performance.knowledge_retrieval_ms = (perf_counter() - knowledge_retrieval_started_at) * 1000
    if matches and has_verified_product_reference(request.question, matches):
        return finalize_chat_response(
            ChatResponse(
                answer=format_knowledge_answer(matches, language),
                category="knowledge",
                language=language,
                sources=[
                    SourceReference(
                        title=match.chunk.title,
                        section=match.chunk.section,
                        path=match.chunk.path,
                        source_url=match.chunk.source_url,
                    )
                    for match in matches
                ],
                tool_calls=["knowledge_search"],
            ),
            performance,
            started_at,
        )

    faq_routing_started_at = perf_counter()
    faq_category = find_faq_category(request.question)
    performance.intent_recognition_ms += (perf_counter() - faq_routing_started_at) * 1000
    if not matches and faq_category != "fallback":
        return finalize_chat_response(
            ChatResponse(
                answer=FAQ_ANSWERS[faq_category][language],
                category=faq_category,
                language=language,
                tool_calls=["fixed_faq"],
            ),
            performance,
            started_at,
        )

    return finalize_chat_response(
        chat_response_from_agent_action(
            agent.handle_knowledge_miss(
                language,
                performance,
                question=request.question,
                session_id=request.session_id,
            ),
            language,
        ),
        performance,
        started_at,
    )


@app.get("/metrics", response_class=PlainTextResponse)
def get_metrics() -> str:
    """Prometheus 可直接抓取的进程指标，不包含问题正文或订单信息。"""

    return metrics.render()


@app.post("/api/admin/knowledge/reload")
def reload_knowledge_base(request: Request) -> dict[str, int]:
    """受管理员会话保护的显式重载；普通检索也会按文件变更自动刷新。"""

    require_admin_session(request)
    return {"generation": reload_knowledge()}


async def authorize_websocket(websocket: WebSocket, scope: str) -> bool:
    """Apply origin and connection limits because HTTP middleware does not cover WebSockets."""

    origin = websocket.headers.get("origin")
    if origin not in settings.allowed_origins:
        security_logger.warning("websocket_origin_rejected scope=%s", scope)
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return False
    try:
        retry_after = rate_limiter.check(
            f"websocket-connect:{scope}:{_client_identifier(websocket)}",
            settings.websocket_rate_limit_per_minute,
        )
    except Exception:
        security_logger.error("websocket_rate_limit_unavailable scope=%s", scope)
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return False
    if retry_after is not None:
        security_logger.warning("websocket_rate_limited scope=%s", scope)
        await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
        return False
    return True


async def wait_for_handoff_event(
    websocket: WebSocket,
    queue: asyncio.Queue[HandoffEvent],
) -> HandoffEvent | None:
    """Wait for either an event or the browser disconnect without database polling."""

    event_task = asyncio.create_task(queue.get())
    receive_task = asyncio.create_task(websocket.receive())
    done, pending = await asyncio.wait({event_task, receive_task}, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
    if receive_task in done:
        message = receive_task.result()
        if message.get("type") == "websocket.disconnect":
            raise WebSocketDisconnect
        return None
    return event_task.result()


@app.websocket("/ws/chat")
async def answer_chat_websocket(websocket: WebSocket) -> None:
    """与 REST 使用同一受控 Agent 链路，适合流式页面或客服工作台接入。"""

    if not await authorize_websocket(websocket, "public-chat"):
        return
    await websocket.accept()
    try:
        while True:
            payload = await websocket.receive_json()
            try:
                retry_after = rate_limiter.check(
                    f"websocket-message:public-chat:{_client_identifier(websocket)}",
                    settings.websocket_rate_limit_per_minute,
                )
                if retry_after is not None:
                    await websocket.send_json(
                        {"detail": {"code": "rate_limited", "message": "请求过于频繁，请稍后再试。"}}
                    )
                    await websocket.close(code=status.WS_1013_TRY_AGAIN_LATER)
                    return
                chat_request = FaqQuestion.model_validate(payload)
                response = answer_chat(chat_request)
                await websocket.send_json(response.model_dump(mode="json"))
            except Exception:
                await websocket.send_json(
                    {"detail": {"code": "invalid_chat_request", "message": "聊天请求格式不正确。"}}
                )
    except (WebSocketDisconnect, asyncio.CancelledError):
        return


@app.websocket("/ws/customer/handoffs/{ticket_id}")
async def stream_customer_handoff(ticket_id: str, websocket: WebSocket) -> None:
    """Send an initial snapshot, then only event-driven updates for this customer."""

    if not await authorize_websocket(websocket, "customer-handoff"):
        return
    account = get_session_account(websocket, "customer")
    if not account:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    try:
        ticket = require_customer_handoff(ticket_id, account.username)
    except HTTPException:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    try:
        await websocket.accept()
        async with handoff_events.subscribe() as events:
            current_ticket = after_sales_repository.get_handoff(ticket.ticket_id)
            if current_ticket is None:
                await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
                return
            payload = customer_handoff_response(current_ticket).model_dump(mode="json")
            await websocket.send_json({"type": "handoff_update", "data": payload})
            while True:
                event = await wait_for_handoff_event(websocket, events)
                if event is None or event.ticket_id != ticket.ticket_id:
                    continue
                current_ticket = after_sales_repository.get_handoff(ticket.ticket_id)
                if current_ticket is None:
                    await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
                    return
                await websocket.send_json(
                    {"type": "handoff_update", "data": customer_handoff_response(current_ticket).model_dump(mode="json")}
                )
    except (WebSocketDisconnect, asyncio.CancelledError):
        return


@app.websocket("/ws/merchant/handoffs")
async def stream_merchant_handoff_queue(websocket: WebSocket) -> None:
    """Send an initial merchant queue, then only relevant change notifications."""

    if not await authorize_websocket(websocket, "merchant-handoff"):
        return
    account = get_session_account(websocket, "merchant")
    if not account:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    merchant_name = account.username

    try:
        await websocket.accept()
        async with handoff_events.subscribe() as events:
            payload = [
                handoff_ticket_response(ticket).model_dump(mode="json")
                for ticket in after_sales_repository.list_handoffs(merchant_name)
            ]
            await websocket.send_json({"type": "handoff_queue_update", "data": payload})
            while True:
                event = await wait_for_handoff_event(websocket, events)
                if event is None or event.merchant_username.casefold() != merchant_name.casefold():
                    continue
                payload = [
                    handoff_ticket_response(ticket).model_dump(mode="json")
                    for ticket in after_sales_repository.list_handoffs(merchant_name)
                ]
                await websocket.send_json({"type": "handoff_queue_update", "data": payload})
    except (WebSocketDisconnect, asyncio.CancelledError):
        return


frontend_dist_directory = PROJECT_ROOT / "frontend" / "dist"
if frontend_dist_directory.is_dir():
    app.mount("/", StaticFiles(directory=frontend_dist_directory, html=True), name="frontend")

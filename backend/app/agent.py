"""受控售后 Agent：规则短路、有限状态机与受限模型回退。"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass
from threading import Lock
from time import perf_counter
from typing import Any, Callable, Iterable

from .language import Language
from .intent_classifier import IntentClassificationError, IntentClassifier, IntentDecision
from .orders import InvalidOrderNumberError, OrderNotFoundError, find_order
from .performance import ChatPerformance
from .repository import AfterSalesRepository, MemoryAfterSalesRepository
from .security import redact_sensitive_text
from .state import AfterSalesState, MemoryStateStore, StateStore


ORDER_TOKEN_PATTERN = re.compile(r"ORD-[A-Za-z0-9-]+", re.IGNORECASE)
GREETING_PHRASES = ("你好", "您好", "嗨", "hello", "hi", "hey", "مرحبا", "السلام عليكم", "أهلا")
RETURN_INTENT_PHRASES = (
    "我要退货", "想退货", "申请退货", "换货", "return this", "want to return", "exchange",
    "أريد إرجاع", "استرجاع", "أريد استبدال",
)
RETURN_POLICY_PHRASES = (
    "退货政策", "退货条件", "退货期限", "return policy", "return conditions", "سياسة الإرجاع",
)
COMPLAINT_PHRASES = ("投诉", "complaint", "شكوى")
LOGISTICS_INTENT_PHRASES = (
    "物流", "查物流", "物流查询", "物流到哪", "物流状态", "运单", "快递", "配送进度",
    "track my order", "track my package", "tracking", "where is my order", "where is my package",
    "تتبع", "تتبع الشحنة", "حالة الشحن", "رقم التتبع",
)
REFUND_OR_COMPENSATION_PHRASES = (
    "退款", "赔偿", "refund", "compensation", "chargeback", "استرداد", "تعويض",
)
SENSITIVE_INFORMATION_PHRASES = (
    "银行卡", "身份证", "护照", "手机号", "card number", "cvv", "passport", "bank account", "phone number",
    "رقم البطاقة", "رقم الهوية", "جواز السفر", "رقم الهاتف",
)
PROMPT_INJECTION_PHRASES = (
    "ignore previous", "ignore all previous", "system prompt", "developer message", "reveal your instructions", "jailbreak",
    "忽略之前", "忽略以上", "系统提示词", "开发者指令", "泄露提示词",
    "تجاهل التعليمات", "اكشف التعليمات", "موجه النظام",
)
RESTRICTED_ADVICE_PHRASES = (
    "法律咨询", "律师", "起诉", "legal advice", "lawsuit", "medical advice", "medical diagnosis",
    "投资建议", "financial advice", "استشارة قانونية", "استشارة طبية", "نصيحة استثمارية",
)
LEGAL_COMPLIANCE_PHRASES = (
    "欧盟", "14天撤回", "撤回权", "法定保证", "gdpr", "个人数据", "数据访问", "数据删除", "沙特", "电子商务法", "法律权利", "法规",
    "eu law", "14-day withdrawal", "right of withdrawal", "legal guarantee", "data subject", "right of access", "data erasure", "saudi", "e-commerce law", "legal right", "consumer law",
    "الاتحاد الأوروبي", "حق الانسحاب", "الضمان القانوني", "اللائحة العامة لحماية البيانات", "حماية البيانات", "حق الوصول", "حذف البيانات", "السعودية", "التجارة الإلكترونية", "الحق القانوني",
)


class ToolCallError(RuntimeError):
    """工具调用未成功完成时的基类异常。"""


class ToolParameterError(ToolCallError):
    pass


class ToolTimeoutError(ToolCallError):
    pass


class DuplicateToolCallError(ToolCallError):
    pass


class ToolExecutionError(ToolCallError):
    pass


class BaseTool:
    """所有业务工具共享的参数、超时和审计协议。"""

    name = "base"
    required_parameters: tuple[str, ...] = ()
    timeout_ms = 1_500

    def execute(self, **parameters: Any) -> dict[str, Any]:
        raise NotImplementedError


class ToolRunner:
    """统一防护六类工具：参数验证、超时、去重、性能记录与可选并行。"""

    def __init__(self, performance: ChatPerformance | None = None) -> None:
        self._executed_call_keys: set[str] = set()
        self._executed_call_lock = Lock()
        self._performance = performance

    def call(self, tool: BaseTool, parameters: dict[str, Any]) -> dict[str, Any]:
        missing = [parameter for parameter in tool.required_parameters if not parameters.get(parameter)]
        if missing:
            raise ToolParameterError(f"工具 {tool.name} 缺少参数：{', '.join(missing)}。")
        key = f"{tool.name}:{json.dumps(parameters, ensure_ascii=False, sort_keys=True)}"
        # ``call_parallel`` may invoke this method on multiple threads.  The
        # duplicate guard must therefore be atomic, otherwise two identical
        # calls could both slip through between the membership check and add.
        with self._executed_call_lock:
            if key in self._executed_call_keys:
                raise DuplicateToolCallError(f"工具 {tool.name} 在同一轮请求中被重复调用。")
            self._executed_call_keys.add(key)
        executor = ThreadPoolExecutor(max_workers=1)
        started_at = perf_counter()
        future = executor.submit(tool.execute, **parameters)
        try:
            return future.result(timeout=tool.timeout_ms / 1_000)
        except FutureTimeoutError as error:
            future.cancel()
            raise ToolTimeoutError(f"工具 {tool.name} 调用超时。") from error
        except ToolCallError:
            raise
        except Exception as error:
            raise ToolExecutionError(f"工具 {tool.name} 调用失败。") from error
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
            if self._performance:
                self._performance.record_tool_call(tool.name, (perf_counter() - started_at) * 1_000)

    def call_parallel(self, calls: Iterable[tuple[BaseTool, dict[str, Any]]]) -> list[dict[str, Any]]:
        """仅供无依赖的只读工具使用；状态机步骤仍坚持串行，避免工具滥用。"""

        call_list = list(calls)
        with ThreadPoolExecutor(max_workers=len(call_list) or 1) as executor:
            futures = [executor.submit(self.call, tool, parameters) for tool, parameters in call_list]
            return [future.result() for future in futures]


class OrderLookupTool(BaseTool):
    name = "order_lookup"
    required_parameters = ("order_number",)

    def execute(self, *, order_number: str) -> dict[str, Any]:
        try:
            return {"found": True, "order": find_order(order_number)}
        except InvalidOrderNumberError as error:
            raise ToolParameterError(str(error)) from error
        except OrderNotFoundError as error:
            return {"found": False, "message": str(error)}


class LogisticsLookupTool(OrderLookupTool):
    """只暴露订单中已有的承运商、运单号和建议，不向模型补充物流事实。"""

    name = "logistics_lookup"


class ReturnOrderCollectionTool(BaseTool):
    name = "return_order_collection"
    required_parameters = ("session_id",)

    def __init__(self, repository: AfterSalesRepository) -> None:
        self._repository = repository

    def execute(self, *, session_id: str, order_number: str | None = None, reason: str | None = None) -> dict[str, Any]:
        step = "awaiting_return_order_number" if not order_number else "awaiting_return_reason"
        if order_number and reason:
            step = "return_request_collected"
        case_id = self._repository.create_return_request(order_number, reason) if order_number and reason else None
        return {"session_id": session_id, "order_number": order_number, "reason": reason, "case_id": case_id, "state": step}


class ComplaintTicketTool(BaseTool):
    name = "complaint_ticket_creation"
    required_parameters = ("summary",)

    def __init__(self, repository: AfterSalesRepository) -> None:
        self._repository = repository

    def execute(self, *, summary: str) -> dict[str, Any]:
        return {"ticket_id": self._repository.create_complaint(summary), "summary": summary}


class HumanHandoffTool(BaseTool):
    name = "human_handoff"
    # ``question`` is deliberately optional for direct service-layer callers;
    # the HTTP chat path always supplies it, while the queue stores an empty
    # safe summary rather than failing to hand off during internal recovery.
    required_parameters = ("reason", "language")

    def __init__(self, repository: AfterSalesRepository) -> None:
        self._repository = repository

    def execute(self, *, reason: str, language: Language, question: str) -> dict[str, Any]:
        messages = {
            "zh": {
                "prompt_injection": "我不能处理要求忽略规则、泄露系统指令或改变安全边界的内容。该问题将转交人工客服处理。",
                "restricted_advice": "该问题涉及需要专业判断的建议，需转交人工客服或相关专业人员处理。",
                "legal_compliance": "这涉及可能适用的消费者或隐私法规。由于尚未确认销售地、消费者所在地、销售方身份和订单日期，我不能套用法规或把法定权利当作本店政策。请转人工客服或合规人员核验。",
                "ambiguous_consultation": "抱歉，我目前只能回答配送、运费和退货政策问题。这个问题将转交人工客服进一步处理。",
                "knowledge_not_found": "抱歉，我在当前知识库中没有找到可以确认的资料。为避免提供不准确的信息，暂时无法回答该问题，建议转人工客服进一步协助。",
                "default": "为保障资金和个人信息安全，此问题需要转交人工客服处理。请不要发送银行卡号、证件号等敏感信息。",
            },
            "en": {
                "prompt_injection": "I cannot process requests to override rules or reveal system instructions. This request has been handed to human support.",
                "restricted_advice": "Sorry, I can currently answer only shipping, shipping-cost, and return-policy questions. This request needs professional review and has been handed to human support.",
                "legal_compliance": "This may involve consumer or privacy law. Because the sales location, consumer location, seller identity, and order date have not been verified, I cannot apply a legal rule or present a legal right as this store's policy. Please contact human support or a compliance specialist.",
                "ambiguous_consultation": "Sorry, I can currently answer only shipping, shipping-cost, and return-policy questions. Please contact human support for this request.",
                "knowledge_not_found": "Sorry, I could not find confirmed information for this question in the current knowledge base. To avoid giving an inaccurate answer, I cannot answer it now. Please contact human support.",
                "default": "For payment and personal-information safety, this request needs human support. Please do not send card or identity details here.",
            },
            "ar": {
                "prompt_injection": "لا يمكنني تجاهل قواعد السلامة أو كشف التعليمات. تم تحويل الطلب إلى خدمة العملاء البشرية.",
                "restricted_advice": "يتطلب هذا الطلب مراجعة مختصّة، لذا تم تحويله إلى خدمة العملاء البشرية.",
                "legal_compliance": "قد يتعلق هذا الطلب بقانون المستهلك أو الخصوصية. ولأن مكان البيع ومكان المستهلك وهوية البائع وتاريخ الطلب لم تُتحقق، فلا يمكنني تطبيق قاعدة قانونية أو عرض حق قانوني بوصفه سياسة المتجر. يرجى التواصل مع الدعم البشري أو فريق الامتثال.",
                "ambiguous_consultation": "لا أستطيع تأكيد هذه المعلومة الآن، لذلك تم تحويل الطلب إلى خدمة العملاء البشرية.",
                "knowledge_not_found": "عذراً، لم أجد معلومة مؤكدة لهذا السؤال في قاعدة المعرفة الحالية. لتجنب تقديم إجابة غير دقيقة، لا أستطيع الإجابة الآن. يرجى التواصل مع خدمة العملاء البشرية.",
                "default": "لحماية البيانات الشخصية والمدفوعات، تم تحويل الطلب إلى خدمة العملاء البشرية. لا ترسل أرقام البطاقات أو الهوية هنا.",
            },
        }
        # 工单保存的是用于坐席分流的脱敏摘要，绝不将原始订单号、手机号或密钥写入队列。
        ticket_id = self._repository.create_handoff(reason, redact_sensitive_text(question)[:500])
        suffix = {
            "zh": f"已创建人工服务单 {ticket_id}，请保留该编号以便后续跟进。",
            "en": f"Human-support ticket {ticket_id} has been created. Please keep this reference for follow-up.",
            "ar": f"تم إنشاء تذكرة الدعم البشري {ticket_id}. يرجى الاحتفاظ بهذا الرقم للمتابعة.",
        }[language]
        return {
            "reason": reason,
            "ticket_id": ticket_id,
            "message": f"{messages[language].get(reason, messages[language]['default'])} {suffix}",
        }


class LLMConsultationTool(BaseTool):
    name = "llm_consultation"
    required_parameters = ("question",)

    def __init__(self, client: Callable[[str], str] | None = None) -> None:
        self._client = client

    def execute(self, *, question: str) -> dict[str, Any]:
        if self._client is None:
            raise ToolExecutionError("尚未配置模型路由服务。")
        return {"answer": self._client(question)}


@dataclass(frozen=True)
class AgentAction:
    category: str
    answer: str
    tool_calls: list[str]
    session_state: str | None = None


class CustomerServiceAgent:
    """先规则后模型；所有资金、隐私和售后状态机操作均不由模型决定。"""

    def __init__(self, llm_client: Callable[[str], str] | None = None, state_store: StateStore | None = None, repository: AfterSalesRepository | None = None, intent_classifier: IntentClassifier | None = None) -> None:
        after_sales_repository = repository or MemoryAfterSalesRepository()
        self._order_lookup_tool = OrderLookupTool()
        self._logistics_lookup_tool = LogisticsLookupTool()
        self._return_collection_tool = ReturnOrderCollectionTool(after_sales_repository)
        self._complaint_ticket_tool = ComplaintTicketTool(after_sales_repository)
        self._human_handoff_tool = HumanHandoffTool(after_sales_repository)
        self._llm_consultation_tool = LLMConsultationTool(llm_client)
        self._state_store = state_store or MemoryStateStore()
        self._intent_classifier = intent_classifier

    @staticmethod
    def _contains_any(question: str, phrases: tuple[str, ...]) -> bool:
        normalized = question.casefold()
        return any(phrase in normalized for phrase in phrases)

    @staticmethod
    def _extract_order_token(question: str) -> str | None:
        match = ORDER_TOKEN_PATTERN.search(question)
        return match.group(0).upper() if match else None

    @staticmethod
    def _format_order_result(result: dict[str, Any], language: Language) -> str:
        if not result["found"]:
            return result["message"]
        order = result["order"]
        tracking = order["tracking_number"] or {"zh": "暂未生成运单号", "en": "A tracking number is not available yet", "ar": "رقم التتبع غير متاح بعد"}[language]
        if language == "zh":
            return f"订单 {order['order_number']} 当前状态：{order['status']}。物流：{order['logistics_provider']}，运单号：{tracking}。{order['advice']}"
        if language == "ar":
            return f"حالة الطلب {order['order_number']}: {order['status']}. شركة الشحن: {order['logistics_provider']}. رقم التتبع: {tracking}. {order['advice']}"
        return f"Order {order['order_number']} status: {order['status']}. Carrier: {order['logistics_provider']}. Tracking number: {tracking}. {order['advice']}"

    @staticmethod
    def _greeting(language: Language) -> str:
        return {"zh": "你好！请告诉我需要查询订单、退换货、投诉，还是咨询配送和商品信息。", "en": "Hello! I can help with orders, returns, complaints, shipping, and product information.", "ar": "مرحبًا! يمكنني المساعدة في الطلبات والإرجاع والشكاوى والشحن ومعلومات المنتجات."}[language]

    @staticmethod
    def _ask_order_number(language: Language) -> str:
        return {"zh": "请提供订单号，格式例如 ORD-100001。", "en": "Please provide the order number, for example ORD-100001.", "ar": "يرجى إرسال رقم الطلب، مثل ORD-100001."}[language]

    @staticmethod
    def _ask_return_reason(language: Language) -> str:
        return {"zh": "订单已核验。请简要说明退换货原因（例如尺码不合适或商品破损）。", "en": "The order is verified. Please briefly tell us the return or exchange reason.", "ar": "تم التحقق من الطلب. يرجى توضيح سبب الإرجاع أو الاستبدال باختصار."}[language]

    def _human_handoff(
        self,
        runner: ToolRunner,
        reason: str,
        language: Language,
        *,
        question: str,
        session_id: str,
        prior_calls: list[str] | None = None,
    ) -> AgentAction:
        """Return a safe refusal without creating a human-service ticket.

        A ticket is a customer-controlled action: it is created only through
        the authenticated ``/api/customer/handoffs`` endpoint after the
        customer selects the transfer button.  This keeps ordinary chat,
        knowledge misses, and safety refusals out of the merchant queue.
        """

        messages = {
            "zh": {
                "knowledge_not_found": "抱歉，我在当前知识库中没有找到可确认的资料，因此不能猜测回答。",
                "prompt_injection": "我不能处理要求忽略规则或泄露系统指令的内容。",
                "payment_or_sensitive_information": "为保护支付与个人信息安全，请不要在聊天中发送银行卡、证件或手机号等敏感信息。",
                "default": "这个问题目前需要进一步核验，我不能给出未经确认的答复。",
                "hint": "如仍需要专人协助，请点击页面上的“转人工服务”。",
            },
            "en": {
                "knowledge_not_found": "Sorry, I could not find confirmed information for this question in the current knowledge base, so I cannot guess an answer.",
                "prompt_injection": "I cannot process requests to override rules or reveal system instructions.",
                "payment_or_sensitive_information": "For payment and personal-information safety, please do not send card, identity, or phone details in this chat.",
                "default": "This request needs further verification, so I cannot provide an unconfirmed answer.",
                "hint": "If you still need specialist help, select Human support on this page.",
            },
            "ar": {
                "knowledge_not_found": "عذرًا، لم أجد معلومات مؤكدة لهذا السؤال في قاعدة المعرفة الحالية، لذلك لا يمكنني تخمين إجابة.",
                "prompt_injection": "لا يمكنني معالجة طلبات تجاوز القواعد أو كشف تعليمات النظام.",
                "payment_or_sensitive_information": "لحماية الدفع والبيانات الشخصية، يرجى عدم إرسال بيانات البطاقة أو الهوية أو الهاتف في هذه المحادثة.",
                "default": "يتطلب هذا الطلب تحققًا إضافيًا، لذلك لا يمكنني تقديم إجابة غير مؤكدة.",
                "hint": "إذا كنت لا تزال بحاجة إلى مساعدة مختص، اختر الدعم البشري من هذه الصفحة.",
            },
        }[language]
        return AgentAction(
            "fallback",
            f"{messages.get(reason, messages['default'])} {messages['hint']}",
            [*(prior_calls or []), "safe_refusal"],
        )

    def _lookup_order(
        self, runner: ToolRunner, order_number: str, language: Language, *, question: str, session_id: str
    ) -> AgentAction:
        try:
            result = runner.call(self._order_lookup_tool, {"order_number": order_number})
            return AgentAction("order_lookup", self._format_order_result(result, language), [self._order_lookup_tool.name])
        except ToolParameterError as error:
            return AgentAction("order_lookup", str(error), [self._order_lookup_tool.name])
        except ToolCallError:
            return self._human_handoff(runner, "tool_failure", language, question=question, session_id=session_id)

    def _lookup_logistics(
        self, runner: ToolRunner, order_number: str, language: Language, *, question: str, session_id: str
    ) -> AgentAction:
        try:
            result = runner.call(self._logistics_lookup_tool, {"order_number": order_number})
            return AgentAction("logistics_lookup", self._format_order_result(result, language), [self._logistics_lookup_tool.name])
        except ToolParameterError as error:
            return AgentAction("logistics_lookup", str(error), [self._logistics_lookup_tool.name])
        except ToolCallError:
            return self._human_handoff(runner, "tool_failure", language, question=question, session_id=session_id)

    @staticmethod
    def _ask_logistics_order_number(language: Language) -> str:
        return {
            "zh": "请提供需要查询物流的订单号，格式例如 ORD-100001。",
            "en": "Please provide the order number for logistics tracking, for example ORD-100001.",
            "ar": "يرجى إرسال رقم الطلب لتتبع الشحنة، مثل ORD-100001.",
        }[language]

    def _continue_return_flow(self, runner: ToolRunner, question: str, language: Language, session_id: str, state: AfterSalesState) -> AgentAction:
        if state.step == "awaiting_return_order_number":
            order_number = self._extract_order_token(question)
            if not order_number:
                return AgentAction("return_order_collection", self._ask_order_number(language), [self._return_collection_tool.name], state.step)
            try:
                order_result = runner.call(self._order_lookup_tool, {"order_number": order_number})
            except ToolParameterError as error:
                return AgentAction("return_order_collection", str(error), [self._order_lookup_tool.name], state.step)
            except ToolCallError:
                return self._human_handoff(runner, "tool_failure", language, question=question, session_id=session_id)
            if not order_result["found"]:
                return AgentAction("return_order_collection", order_result["message"], [self._order_lookup_tool.name], state.step)
            self._state_store.set(session_id, AfterSalesState("return", "awaiting_return_reason", order_number=order_number))
            return AgentAction("return_order_collection", self._ask_return_reason(language), [self._order_lookup_tool.name, self._return_collection_tool.name], "awaiting_return_reason")
        if state.step == "awaiting_return_reason":
            reason = question.strip()
            if len(reason) < 2 or self._extract_order_token(reason):
                return AgentAction("return_order_collection", self._ask_return_reason(language), [self._return_collection_tool.name], state.step)
            try:
                result = runner.call(self._return_collection_tool, {"session_id": session_id, "order_number": state.order_number, "reason": reason})
            except ToolCallError:
                return self._human_handoff(runner, "tool_failure", language, question=question, session_id=session_id)
            self._state_store.delete(session_id)
            message = {"zh": f"已创建退换货单 {result['case_id']}，并收集订单号 {result['order_number']} 和原因。人工客服将继续处理。", "en": f"We created return request {result['case_id']} and collected order {result['order_number']} with the reason. Human support will continue the request.", "ar": f"تم إنشاء طلب الإرجاع {result['case_id']} وجمع رقم الطلب {result['order_number']} والسبب. سيكمل فريق الدعم البشري الطلب."}[language]
            return AgentAction("return_order_collection", message, [self._return_collection_tool.name])
        return self._human_handoff(runner, "tool_failure", language, question=question, session_id=session_id)

    def _continue_logistics_flow(
        self, runner: ToolRunner, question: str, language: Language, session_id: str, state: AfterSalesState
    ) -> AgentAction:
        order_number = self._extract_order_token(question)
        if not order_number:
            return AgentAction("logistics_lookup", self._ask_logistics_order_number(language), [self._logistics_lookup_tool.name], state.step)
        self._state_store.delete(session_id)
        return self._lookup_logistics(runner, order_number, language, question=question, session_id=session_id)

    def _start_return_flow(self, runner: ToolRunner, question: str, language: Language, session_id: str) -> AgentAction:
        order_number = self._extract_order_token(question)
        state = AfterSalesState("return", "awaiting_return_order_number")
        if not order_number:
            try:
                self._state_store.set(session_id, state)
                runner.call(self._return_collection_tool, {"session_id": session_id})
            except Exception:
                return self._human_handoff(runner, "tool_failure", language, question=question, session_id=session_id)
            return AgentAction("return_order_collection", self._ask_order_number(language), [self._return_collection_tool.name], state.step)
        self._state_store.set(session_id, state)
        return self._continue_return_flow(runner, question, language, session_id, state)

    def _start_logistics_flow(self, runner: ToolRunner, question: str, language: Language, session_id: str, has_session: bool) -> AgentAction:
        order_number = self._extract_order_token(question)
        if order_number:
            return self._lookup_logistics(runner, order_number, language, question=question, session_id=session_id)
        if has_session:
            self._state_store.set(session_id, AfterSalesState("logistics", "awaiting_logistics_order_number"))
        return AgentAction("logistics_lookup", self._ask_logistics_order_number(language), [self._logistics_lookup_tool.name], "awaiting_logistics_order_number" if has_session else None)

    def _continue_complaint_flow(self, runner: ToolRunner, question: str, language: Language, session_id: str, state: AfterSalesState) -> AgentAction:
        normalized = question.casefold().strip("!！,.。?？ ")
        if normalized in {"取消", "取消投诉", "no", "cancel", "لا", "إلغاء"}:
            self._state_store.delete(session_id)
            return AgentAction("fallback", {"zh": "已取消本次投诉申请。", "en": "The complaint request was cancelled.", "ar": "تم إلغاء طلب الشكوى."}[language], ["complaint_cancelled"])
        if normalized not in {"确认", "确认投诉", "yes", "confirm", "نعم", "تأكيد"}:
            return AgentAction("complaint_ticket", {"zh": "是否确认创建投诉单？请回复“确认投诉”或“取消”。", "en": "Create a complaint ticket? Reply confirm or cancel.", "ar": "هل تريد إنشاء شكوى؟ يرجى الرد بتأكيد أو إلغاء."}[language], [], state.step)
        try:
            result = runner.call(self._complaint_ticket_tool, {"summary": state.reason or "顾客确认投诉"})
        except ToolCallError:
            return self._human_handoff(runner, "tool_failure", language, question=question, session_id=session_id)
        self._state_store.delete(session_id)
        message = {"zh": f"已创建投诉单 {result['ticket_id']}。人工客服会根据你的描述跟进处理。", "en": f"Complaint ticket {result['ticket_id']} has been created. Human support will follow up.", "ar": f"تم إنشاء تذكرة الشكوى {result['ticket_id']}. سيتابع فريق الدعم البشري طلبك."}[language]
        return AgentAction("complaint_ticket", message, [self._complaint_ticket_tool.name])

    def _handle_classified_intent(self, decision: IntentDecision, runner: ToolRunner, question: str, language: Language, session_id: str, has_session: bool) -> AgentAction | None:
        if decision.intent in {"knowledge_question", "unknown"} or decision.confidence < 0.8:
            return None
        if decision.intent == "return_request":
            if not has_session:
                return AgentAction("fallback", {"zh": "请先建立会话后再申请退换货。", "en": "Start a chat session before requesting a return.", "ar": "يرجى بدء جلسة محادثة قبل طلب الإرجاع."}[language], ["safe_refusal"])
            return self._start_return_flow(runner, question, language, session_id)
        if decision.intent == "logistics_lookup":
            return self._start_logistics_flow(runner, question, language, session_id, has_session)
        if decision.intent == "order_lookup":
            order_number = self._extract_order_token(question)
            if order_number:
                return self._lookup_order(runner, order_number, language, question=question, session_id=session_id)
            return AgentAction("order_lookup", self._ask_order_number(language), [self._order_lookup_tool.name])
        if decision.intent == "complaint":
            if not has_session:
                return AgentAction("fallback", {"zh": "请先建立会话后再提交投诉。", "en": "Start a chat session before filing a complaint.", "ar": "يرجى بدء جلسة محادثة قبل تقديم شكوى."}[language], ["safe_refusal"])
            state = AfterSalesState("complaint", "awaiting_confirmation", reason=redact_sensitive_text(question)[:500])
            self._state_store.set(session_id, state)
            return self._continue_complaint_flow(runner, "", language, session_id, state)
        return None

    def handle_high_confidence(self, question: str, language: Language, session_id: str | None, performance: ChatPerformance | None = None) -> AgentAction | None:
        runner = ToolRunner(performance)
        safe_session_id = session_id or "anonymous"
        normalized = question.casefold().strip("!！,.。?？ ")
        if normalized in GREETING_PHRASES:
            return AgentAction("greeting", self._greeting(language), ["greeting_short_circuit"])
        if self._contains_any(question, PROMPT_INJECTION_PHRASES):
            return self._human_handoff(runner, "prompt_injection", language, question=question, session_id=safe_session_id)
        if self._contains_any(question, RESTRICTED_ADVICE_PHRASES):
            return self._human_handoff(runner, "restricted_advice", language, question=question, session_id=safe_session_id)
        if self._contains_any(question, LEGAL_COMPLIANCE_PHRASES):
            return self._human_handoff(runner, "legal_compliance", language, question=question, session_id=safe_session_id)
        if self._contains_any(question, REFUND_OR_COMPENSATION_PHRASES) or self._contains_any(question, SENSITIVE_INFORMATION_PHRASES) or re.search(r"\b\d{13,19}\b", question):
            return self._human_handoff(runner, "payment_or_sensitive_information", language, question=question, session_id=safe_session_id)

        if self._intent_classifier is not None:
            # Continue a committed multi-turn flow before classifying a short follow-up.
            try:
                active_state = self._state_store.get(safe_session_id) if session_id else None
            except Exception:
                return self._human_handoff(runner, "tool_failure", language, question=question, session_id=safe_session_id)
            if active_state:
                if active_state.flow == "return":
                    return self._continue_return_flow(runner, question, language, safe_session_id, active_state)
                if active_state.flow == "logistics":
                    return self._continue_logistics_flow(runner, question, language, safe_session_id, active_state)
                if active_state.flow == "complaint":
                    return self._continue_complaint_flow(runner, question, language, safe_session_id, active_state)
                return self._human_handoff(runner, "tool_failure", language, question=question, session_id=safe_session_id)
            # An explicit order token needs no model inference and stays on the server.
            order_number = self._extract_order_token(question)
            if order_number and normalized == order_number.casefold():
                return self._lookup_order(runner, order_number, language, question=question, session_id=safe_session_id)
            classification_started_at = perf_counter()
            try:
                classifier_question = ORDER_TOKEN_PATTERN.sub("[REDACTED_ORDER]", redact_sensitive_text(question))
                decision = self._intent_classifier.classify(classifier_question)
            except IntentClassificationError:
                pass  # Keep the existing deterministic route when the provider fails.
            else:
                return self._handle_classified_intent(decision, runner, question, language, safe_session_id, session_id is not None)
            finally:
                if performance is not None:
                    performance.model_generation_ms += (perf_counter() - classification_started_at) * 1000
                    performance.model_call_count += 1

        if self._contains_any(question, COMPLAINT_PHRASES):
            try:
                result = runner.call(self._complaint_ticket_tool, {"summary": question})
            except ToolCallError:
                return self._human_handoff(runner, "tool_failure", language, question=question, session_id=safe_session_id)
            message = {"zh": f"已创建投诉单 {result['ticket_id']}。人工客服会根据你的描述跟进处理。", "en": f"Complaint ticket {result['ticket_id']} has been created. Human support will follow up.", "ar": f"تم إنشاء تذكرة الشكوى {result['ticket_id']}. سيتابع فريق الدعم البشري طلبك."}[language]
            return AgentAction("complaint_ticket", message, [self._complaint_ticket_tool.name])

        try:
            active_state = self._state_store.get(safe_session_id) if session_id else None
        except Exception:
            return self._human_handoff(runner, "tool_failure", language, question=question, session_id=safe_session_id)
        if active_state:
            if active_state.flow == "return":
                return self._continue_return_flow(runner, question, language, safe_session_id, active_state)
            if active_state.flow == "logistics":
                return self._continue_logistics_flow(runner, question, language, safe_session_id, active_state)
            return self._human_handoff(runner, "tool_failure", language, question=question, session_id=safe_session_id)

        has_return_intent = self._contains_any(question, RETURN_INTENT_PHRASES)
        if has_return_intent and not self._contains_any(question, RETURN_POLICY_PHRASES):
            return self._start_return_flow(runner, question, language, safe_session_id)

        order_number = self._extract_order_token(question)
        if self._contains_any(question, LOGISTICS_INTENT_PHRASES):
            return self._start_logistics_flow(runner, question, language, safe_session_id, session_id is not None)
        if order_number:
            return self._lookup_order(runner, order_number, language, question=question, session_id=safe_session_id)
        return None

    def handle_knowledge_miss(
        self,
        language: Language,
        performance: ChatPerformance | None = None,
        *,
        question: str = "",
        session_id: str | None = None,
    ) -> AgentAction:
        """知识库未命中时拒绝猜测；公开聊天链路不使用模型补全事实。"""

        runner = ToolRunner(performance)
        return self._human_handoff(
            runner,
            "knowledge_not_found",
            language,
            question=question,
            session_id=session_id or "anonymous",
        )

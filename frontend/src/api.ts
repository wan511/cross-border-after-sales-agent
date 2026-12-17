/** 后端基础地址可通过 VITE_API_BASE_URL 覆盖，便于以后部署到线上。 */
const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export type Language = "zh" | "en" | "ar";
export type AccountRole = "admin" | "customer" | "merchant";
export type RegisterableAccountRole = Exclude<AccountRole, "admin">;
export type AccountAuthResponse = {
  authenticated: boolean;
  username: string;
  role: AccountRole;
  account_status: "active" | "pending";
  expires_in_seconds: number;
};
export type HealthResponse = { status: "ok"; service: string };
export type FaqCategory = "shipping" | "shipping_fee" | "returns" | "fallback";
export type ChatCategory =
  | FaqCategory
  | "knowledge"
  | "order_lookup"
  | "logistics_lookup"
  | "return_order_collection"
  | "complaint_ticket"
  | "human_handoff"
  | "llm_consultation"
  | "greeting";

export type FaqResponse = { answer: string; category: FaqCategory; language: Language };
export type SourceReference = { title: string; section: string; path: string; source_url?: string };
export type ChatPerformance = {
  intent_recognition_ms: number;
  knowledge_retrieval_ms: number;
  model_generation_ms: number;
  tool_call_ms: number;
  total_ms: number;
  model_call_count: number;
  tool_call_count: number;
};
export type ChatResponse = {
  answer: string;
  category: ChatCategory;
  language: Language;
  sources: SourceReference[];
  tool_calls: string[];
  session_state: string | null;
  performance: ChatPerformance;
};
export type OrderQueryResponse = {
  order_number: string;
  status: string;
  logistics_provider: string;
  tracking_number: string | null;
  advice: string;
};
export type CustomerOrder = OrderQueryResponse & { customer_username: string; merchant_username: string };
export type FulfillmentItem = {
  order_number: string;
  product_name: string;
  quantity: number;
  status: string;
};
export type MerchantOrderOverview = {
  shipped_items: FulfillmentItem[];
  pending_items: FulfillmentItem[];
};
export type MerchantProduct = {
  product_id: string;
  name: string;
  description: string;
  price_cents: number;
  stock_quantity: number;
  status: "active" | "archived";
  created_at: string;
};
export type CreateMerchantProductInput = Pick<MerchantProduct, "name" | "description" | "price_cents" | "stock_quantity">;
export type HandoffStatus = "queued" | "claimed" | "completed" | "cancelled" | "expired";
export type HandoffPriority = "normal" | "high";
export type HandoffTicket = {
  ticket_id: string;
  reason: string;
  summary: string;
  status: HandoffStatus;
  assigned_agent: string | null;
  merchant_username: string;
  order_number: string;
  created_at: string;
  priority: HandoffPriority;
  sla_due_at: string;
  resolution_note: string;
  customer_rating: number | null;
};
export type HandoffMessage = {
  message_id: number;
  sender_role: "customer" | "assistant" | "merchant";
  content: string;
  created_at: string;
};
export type CustomerHandoff = {
  ticket_id: string;
  status: HandoffStatus;
  assigned_agent: string | null;
  merchant_username: string;
  order_number: string;
  priority: HandoffPriority;
  sla_due_at: string;
  messages: HandoffMessage[];
  resolution_note: string;
  customer_rating: number | null;
  customer_feedback: string;
};
export type PendingMerchant = { username: string; account_status: "pending" | "active" };
export type AdminAccount = {
  username: string;
  role: AccountRole;
  account_status: "active" | "pending" | "disabled";
};
export type AuditEvent = { event_type: string; actor_username: string; subject: string; detail: string; created_at: string };

type ApiErrorResponse = { detail?: { message?: string } };
type TranscriptMessage = { sender_role: "customer" | "assistant"; content: string };

function apiUrl(path: string): string {
  return `${apiBaseUrl.replace(/\/$/, "")}${path}`;
}

function websocketUrl(path: string): string {
  return apiUrl(path).replace(/^http:/, "ws:").replace(/^https:/, "wss:");
}

async function errorMessage(response: Response, fallback: string): Promise<string> {
  const errorBody = (await response.json().catch(() => null)) as ApiErrorResponse | null;
  return errorBody?.detail?.message ?? fallback;
}

export function getHealthUrl(): string { return apiUrl("/api/health"); }
export function getFaqUrl(): string { return apiUrl("/api/faq"); }
export function getChatUrl(): string { return apiUrl("/api/chat"); }
export function getOrderQueryUrl(): string { return apiUrl("/api/orders/query"); }
export function getCustomerHandoffSocketUrl(ticketId: string): string {
  return websocketUrl(`/ws/customer/handoffs/${ticketId}`);
}
export function getMerchantHandoffSocketUrl(): string { return websocketUrl("/ws/merchant/handoffs"); }

export async function fetchHealth(): Promise<HealthResponse> {
  const response = await fetch(getHealthUrl());
  if (!response.ok) throw new Error(`后端健康检查失败：${response.status}`);
  return (await response.json()) as HealthResponse;
}

export async function askFaq(question: string): Promise<FaqResponse> {
  const response = await fetch(getFaqUrl(), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }),
  });
  if (!response.ok) throw new Error(`FAQ 请求失败：${response.status}`);
  return (await response.json()) as FaqResponse;
}

export async function askChat(question: string, sessionId?: string): Promise<ChatResponse> {
  const response = await fetch(getChatUrl(), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, session_id: sessionId }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, `聊天请求失败：${response.status}`));
  return (await response.json()) as ChatResponse;
}

export async function queryOrder(orderNumber: string, language?: Language): Promise<OrderQueryResponse> {
  const response = await fetch(apiUrl("/api/customer/orders/query"), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ order_number: orderNumber, language }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, `订单查询失败：${response.status}`));
  return (await response.json()) as OrderQueryResponse;
}

export async function registerAccount(role: RegisterableAccountRole, username: string, password: string): Promise<AccountAuthResponse> {
  const response = await fetch(apiUrl("/api/auth/register"), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ role, username, password }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "账号注册失败，请检查输入后重试。"));
  return (await response.json()) as AccountAuthResponse;
}

export async function loginAccount(role: AccountRole, username: string, password: string, mfaCode?: string): Promise<AccountAuthResponse> {
  const response = await fetch(apiUrl("/api/auth/login"), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ role, username, password, mfa_code: mfaCode || undefined }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "账号、身份或密码不正确。"));
  return (await response.json()) as AccountAuthResponse;
}

export async function logoutAccount(): Promise<void> {
  await fetch(apiUrl("/api/auth/logout"), { method: "POST", credentials: "include" });
}

export async function changeAccountPassword(currentPassword: string, newPassword: string): Promise<void> {
  const response = await fetch(apiUrl("/api/auth/password"), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "Unable to update the password."));
}

export async function getAccountSession(): Promise<AccountAuthResponse | null> {
  const response = await fetch(apiUrl("/api/auth/session"), { credentials: "include" });
  return response.ok ? (await response.json()) as AccountAuthResponse : null;
}

export async function getCustomerOrders(language?: Language): Promise<CustomerOrder[]> {
  const query = language ? `?language=${encodeURIComponent(language)}` : "";
  const response = await fetch(apiUrl(`/api/customer/orders${query}`), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "Unable to load your orders."));
  return (await response.json()) as CustomerOrder[];
}

export async function getMerchantOrders(): Promise<MerchantOrderOverview> {
  const response = await fetch(apiUrl("/api/admin/orders/overview"), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "无法加载商品履约数据。"));
  return (await response.json()) as MerchantOrderOverview;
}

export async function getMerchantProducts(): Promise<MerchantProduct[]> {
  const response = await fetch(apiUrl("/api/merchant/products"), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "无法加载商品列表。"));
  return (await response.json()) as MerchantProduct[];
}

export async function createMerchantProduct(input: CreateMerchantProductInput): Promise<MerchantProduct> {
  const response = await fetch(apiUrl("/api/merchant/products"), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "商品暂时无法上架，请稍后重试。"));
  return (await response.json()) as MerchantProduct;
}

export async function getPendingMerchants(): Promise<PendingMerchant[]> {
  const response = await fetch(apiUrl("/api/admin/merchants/pending"), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "无法加载待审核商家。"));
  return (await response.json()) as PendingMerchant[];
}

export async function approveMerchant(username: string): Promise<PendingMerchant> {
  const response = await fetch(apiUrl("/api/admin/merchants/approve"), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "无法审核该商家账号。"));
  return (await response.json()) as PendingMerchant;
}

export async function getAdminAccounts(): Promise<AdminAccount[]> {
  const response = await fetch(apiUrl("/api/admin/accounts"), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "无法加载账号列表。"));
  return (await response.json()) as AdminAccount[];
}

export async function updateAccountStatus(username: string, accountStatus: "active" | "disabled"): Promise<AdminAccount> {
  const response = await fetch(apiUrl("/api/admin/accounts/status"), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, account_status: accountStatus }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "无法更新账号状态。"));
  return (await response.json()) as AdminAccount;
}

export async function getMerchantHandoffs(): Promise<HandoffTicket[]> {
  const response = await fetch(apiUrl("/api/admin/handoffs"), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "无法加载人工服务队列。"));
  return (await response.json()) as HandoffTicket[];
}

export async function claimMerchantHandoff(ticketId: string, agentName: string): Promise<HandoffTicket> {
  const response = await fetch(apiUrl(`/api/admin/handoffs/${ticketId}/claim`), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ agent_name: agentName }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "该会话已被其他商家认领。"));
  return (await response.json()) as HandoffTicket;
}

export async function getMerchantHandoffMessages(ticketId: string): Promise<HandoffMessage[]> {
  const response = await fetch(apiUrl(`/api/admin/handoffs/${ticketId}/messages`), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "无法加载会话记录。"));
  return (await response.json()) as HandoffMessage[];
}

export async function sendMerchantHandoffMessage(ticketId: string, agentName: string, content: string): Promise<HandoffMessage> {
  const response = await fetch(apiUrl(`/api/admin/handoffs/${ticketId}/messages`), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ agent_name: agentName, content }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "无法发送人工回复。"));
  return (await response.json()) as HandoffMessage;
}

export async function completeMerchantHandoff(ticketId: string, agentName: string, resolutionNote = ""): Promise<HandoffTicket> {
  const response = await fetch(apiUrl(`/api/admin/handoffs/${ticketId}/complete`), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ agent_name: agentName, resolution_note: resolutionNote }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "无法完成该会话。"));
  return (await response.json()) as HandoffTicket;
}

export async function releaseMerchantHandoff(ticketId: string): Promise<HandoffTicket> {
  const response = await fetch(apiUrl(`/api/admin/handoffs/${ticketId}/release`), { method: "POST", credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "Unable to release this ticket."));
  return (await response.json()) as HandoffTicket;
}

export async function getAuditEvents(): Promise<AuditEvent[]> {
  const response = await fetch(apiUrl("/api/admin/audit-events"), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "Unable to load audit events."));
  return (await response.json()) as AuditEvent[];
}

export async function createCustomerHandoff(
  orderNumber: string,
  merchantUsername: string,
  language: Language,
  messages: TranscriptMessage[],
  priority: HandoffPriority = "normal",
): Promise<CustomerHandoff> {
  const response = await fetch(apiUrl("/api/customer/handoffs"), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ order_number: orderNumber, merchant_username: merchantUsername, language, messages, priority }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "暂时无法转接人工客服。"));
  return (await response.json()) as CustomerHandoff;
}

export async function getCustomerHandoff(ticketId: string): Promise<CustomerHandoff> {
  const response = await fetch(apiUrl(`/api/customer/handoffs/${ticketId}`), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "无法更新人工服务状态。"));
  return (await response.json()) as CustomerHandoff;
}

export async function getCustomerHandoffs(): Promise<CustomerHandoff[]> {
  const response = await fetch(apiUrl("/api/customer/handoffs"), { credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "无法加载已有的人工服务。"));
  return (await response.json()) as CustomerHandoff[];
}

export async function sendCustomerHandoffMessage(ticketId: string, content: string): Promise<HandoffMessage> {
  const response = await fetch(apiUrl(`/api/customer/handoffs/${ticketId}/messages`), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ content }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "人工客服尚未接入，请稍后重试。"));
  return (await response.json()) as HandoffMessage;
}

export async function cancelCustomerHandoff(ticketId: string): Promise<CustomerHandoff> {
  const response = await fetch(apiUrl(`/api/customer/handoffs/${ticketId}/cancel`), { method: "POST", credentials: "include" });
  if (!response.ok) throw new Error(await errorMessage(response, "Unable to cancel this ticket."));
  return (await response.json()) as CustomerHandoff;
}

export async function rateCustomerHandoff(ticketId: string, rating: number, feedback: string): Promise<CustomerHandoff> {
  const response = await fetch(apiUrl(`/api/customer/handoffs/${ticketId}/rating`), {
    method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rating, feedback }),
  });
  if (!response.ok) throw new Error(await errorMessage(response, "Unable to submit your rating."));
  return (await response.json()) as CustomerHandoff;
}

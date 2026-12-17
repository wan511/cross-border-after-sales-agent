import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import App from "./App";

type MockResponse = { status?: number; body?: unknown };

function response({ status = 200, body = {} }: MockResponse): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function installApiMock(chat: MockResponse | MockResponse[], order: MockResponse = { body: {} }): ReturnType<typeof vi.fn> {
  let chatCallCount = 0;
  const mock = vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/api/auth/session")) return Promise.resolve(response({ status: 401 }));
    if (url.endsWith("/api/auth/login")) {
      return Promise.resolve(response({ body: {
        authenticated: true, username: "customer-lin", role: "customer", account_status: "active", expires_in_seconds: 3600,
      } }));
    }
    if (url.endsWith("/api/customer/orders") || url.endsWith("/api/customer/handoffs")) {
      return Promise.resolve(response({ body: [] }));
    }
    if (url.endsWith("/api/customer/orders/query")) return Promise.resolve(response(order));
    if (url.endsWith("/api/chat")) {
      const next = Array.isArray(chat) ? chat[Math.min(chatCallCount++, chat.length - 1)] : chat;
      return Promise.resolve(response(next));
    }
    return Promise.reject(new Error(`Unexpected request: ${url}`));
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;

  constructor() { FakeWebSocket.instances.push(this); }
  close() {}
  emitMessage() { this.onmessage?.(); }
}

function installMerchantApiMock(): ReturnType<typeof vi.fn> {
  let messageRequestCount = 0;
  let products: Array<Record<string, unknown>> = [];
  const ticket = {
    ticket_id: "TKT-1", reason: "人工协助", summary: "需要客服协助", status: "queued", assigned_agent: null,
    merchant_username: "merchant-lin", order_number: "ORD-100001", created_at: "2026-09-15T04:00:00Z",
    priority: "normal", sla_due_at: "2026-09-15T05:00:00Z", resolution_note: "", customer_rating: null,
  };
  const mock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/api/auth/session")) return Promise.resolve(response({ status: 401 }));
    if (url.endsWith("/api/auth/login")) return Promise.resolve(response({ body: {
      authenticated: true, username: "merchant-lin", role: "merchant", account_status: "active", expires_in_seconds: 3600,
    } }));
    if (url.endsWith("/api/admin/orders/overview")) return Promise.resolve(response({ body: { shipped_items: [], pending_items: [] } }));
    if (url.endsWith("/api/merchant/products")) {
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as { name: string; description: string; price_cents: number; stock_quantity: number };
        const product = { product_id: "PRD-000001", ...body, status: "active", created_at: "2026-09-15T04:00:00Z" };
        products = [product, ...products];
        return Promise.resolve(response({ status: 201, body: product }));
      }
      return Promise.resolve(response({ body: products }));
    }
    if (url.endsWith("/api/admin/handoffs/TKT-1/messages")) {
      messageRequestCount += 1;
      const messages = [{ message_id: 1, sender_role: "customer", content: "初始问题", created_at: "2026-09-15T04:00:00Z" }];
      if (messageRequestCount > 1) messages.push({ message_id: 2, sender_role: "customer", content: "顾客补充问题", created_at: "2026-09-15T04:01:00Z" });
      return Promise.resolve(response({ body: messages }));
    }
    if (url.endsWith("/api/admin/handoffs")) return Promise.resolve(response({ body: [ticket] }));
    return Promise.reject(new Error(`Unexpected request: ${url}`));
  });
  vi.stubGlobal("fetch", mock);
  vi.stubGlobal("WebSocket", FakeWebSocket);
  return mock;
}

async function loginAsCustomer() {
  const user = userEvent.setup();
  render(<App />);
  await user.type(await screen.findByLabelText("用户名"), "customer-lin");
  await user.type(screen.getByLabelText("密码"), "safe-customer-pass");
  await user.click(screen.getByRole("button", { name: /^进入顾客端/ }));
  await screen.findByRole("heading", { name: "顾客服务" });
  return user;
}

async function loginAsMerchant() {
  const user = userEvent.setup();
  render(<App />);
  await user.click(await screen.findByRole("button", { name: /商家/ }));
  await user.type(screen.getByLabelText("用户名"), "merchant-lin");
  await user.type(screen.getByLabelText("密码"), "safe-merchant-pass");
  await user.click(screen.getByRole("button", { name: /登录商家端/ }));
  await screen.findByRole("heading", { name: "概览" });
  return user;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  FakeWebSocket.instances = [];
});

it("logs in and renders a customer chat response", async () => {
  const fetchMock = installApiMock({ body: {
    answer: "配送通常需要 5–10 个工作日。", category: "shipping", language: "zh", sources: [{ title: "配送政策", section: "配送时效", path: "data/knowledge/zh/shipping.md" }], tool_calls: ["fixed_faq"], session_state: null,
    performance: { intent_recognition_ms: 0, knowledge_retrieval_ms: 0, model_generation_ms: 0, tool_call_ms: 0, total_ms: 0, model_call_count: 0, tool_call_count: 0 },
  } });
  const user = await loginAsCustomer();

  await user.type(screen.getByPlaceholderText("例如：配送需要多久？"), "配送需要多久？");
  await user.click(screen.getByRole("button", { name: "发送" }));

  expect(await screen.findByText("配送通常需要 5–10 个工作日。")).toBeTruthy();
  expect(screen.getByText("配送政策 · 配送时效")).toBeTruthy();
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("/api/chat"), expect.objectContaining({ method: "POST" }),
  ));
});

it("keeps a failed chat message and retries it", async () => {
  const fetchMock = installApiMock([
    { status: 503, body: { detail: { message: "客服服务暂时不可用。" } } },
    { body: {
      answer: "服务已恢复。", category: "fallback", language: "zh", sources: [], tool_calls: [], session_state: null,
      performance: { intent_recognition_ms: 0, knowledge_retrieval_ms: 0, model_generation_ms: 0, tool_call_ms: 0, total_ms: 0, model_call_count: 0, tool_call_count: 0 },
    } },
  ]);
  const user = await loginAsCustomer();

  await user.type(screen.getByPlaceholderText("例如：配送需要多久？"), "配送需要多久？");
  await user.click(screen.getByRole("button", { name: "发送" }));

  expect(await screen.findByText("客服服务暂时不可用。")).toBeTruthy();
  expect(screen.getAllByText("配送需要多久？")).toHaveLength(2);
  await user.click(screen.getByRole("button", { name: "重试" }));
  expect(await screen.findByText("服务已恢复。")).toBeTruthy();
  await waitFor(() => expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/api/chat"))).toHaveLength(2));
});

it("renders a controlled order lookup error", async () => {
  installApiMock(
    { body: {} },
    { status: 404, body: { detail: { message: "未找到该订单。" } } },
  );
  const user = await loginAsCustomer();

  await user.type(screen.getByPlaceholderText("例如：ORD-100001"), "ORD-999999");
  await user.click(screen.getByRole("button", { name: "查询" }));

  expect(await screen.findByText("未找到该订单。")).toBeTruthy();
});

it("explains why human support is unavailable without an eligible order", async () => {
  installApiMock({ body: {} });
  await loginAsCustomer();

  expect(await screen.findByText("人工服务需要关联您的订单，以便安全地转给对应商家。当前没有可关联订单。")).toBeTruthy();
  expect((screen.getByRole("button", { name: "转人工服务" }) as HTMLButtonElement).disabled).toBe(true);
});

it("refreshes the open merchant conversation after a queue event", async () => {
  installMerchantApiMock();
  const user = await loginAsMerchant();

  await user.click(screen.getByRole("button", { name: /人工会话/ }));
  await user.click(await screen.findByRole("button", { name: /需要客服协助/ }));
  expect(await screen.findByText("初始问题")).toBeTruthy();

  FakeWebSocket.instances.at(-1)?.emitMessage();
  expect(await screen.findByText("顾客补充问题")).toBeTruthy();
});

it("allows a merchant to publish a product and see it immediately", async () => {
  const fetchMock = installMerchantApiMock();
  const user = await loginAsMerchant();

  await user.click(screen.getByRole("button", { name: /商品管理/ }));
  await user.type(await screen.findByLabelText("商品名称"), "可折叠旅行收纳箱");
  await user.type(screen.getByLabelText("商品描述"), "轻量防泼水，适合短途出行。");
  await user.type(screen.getByLabelText("售价（元）"), "129");
  await user.type(screen.getByLabelText("库存数量"), "24");
  await user.click(screen.getByRole("button", { name: "上架商品" }));

  expect(await screen.findByText("商品已上架。")).toBeTruthy();
  expect(screen.getByText("可折叠旅行收纳箱")).toBeTruthy();
  expect(screen.getByText("库存数量 24")).toBeTruthy();
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
    expect.stringContaining("/api/merchant/products"), expect.objectContaining({ method: "POST" }),
  ));
});

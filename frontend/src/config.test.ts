import { describe, expect, it } from "vitest";

import {
  getChatUrl,
  getCustomerHandoffSocketUrl,
  getFaqUrl,
  getHealthUrl,
  getMerchantHandoffSocketUrl,
  getOrderQueryUrl,
} from "./api";

describe("getHealthUrl", () => {
  it("uses the local API health endpoint by default", () => {
    expect(getHealthUrl()).toBe("http://127.0.0.1:8000/api/health");
  });
});

describe("getFaqUrl", () => {
  it("uses the local API FAQ endpoint by default", () => {
    expect(getFaqUrl()).toBe("http://127.0.0.1:8000/api/faq");
  });
});

describe("getChatUrl", () => {
  it("uses the local API chat endpoint by default", () => {
    expect(getChatUrl()).toBe("http://127.0.0.1:8000/api/chat");
  });
});

describe("getOrderQueryUrl", () => {
  it("uses the local API order-query endpoint by default", () => {
    expect(getOrderQueryUrl()).toBe("http://127.0.0.1:8000/api/orders/query");
  });
});

describe("handoff WebSocket URLs", () => {
  it("uses the API host with the ws protocol for customer updates", () => {
    expect(getCustomerHandoffSocketUrl("HND-000001")).toBe(
      "ws://127.0.0.1:8000/ws/customer/handoffs/HND-000001",
    );
  });

  it("uses the merchant queue WebSocket endpoint", () => {
    expect(getMerchantHandoffSocketUrl()).toBe("ws://127.0.0.1:8000/ws/merchant/handoffs");
  });
});

import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";

import {
  askChat,
  changeAccountPassword,
  approveMerchant,
  cancelCustomerHandoff,
  claimMerchantHandoff,
  completeMerchantHandoff,
  createCustomerHandoff,
  createMerchantProduct,
  getCustomerHandoff,
  getCustomerHandoffs,
  getCustomerHandoffSocketUrl,
  getCustomerOrders,
  getAccountSession,
  getAdminAccounts,
  getAuditEvents,
  getMerchantHandoffMessages,
  getMerchantHandoffSocketUrl,
  getMerchantHandoffs,
  getMerchantOrders,
  getMerchantProducts,
  getPendingMerchants,
  loginAccount,
  logoutAccount,
  queryOrder,
  registerAccount,
  releaseMerchantHandoff,
  rateCustomerHandoff,
  sendCustomerHandoffMessage,
  sendMerchantHandoffMessage,
  type ChatCategory,
  type ChatResponse,
  type CustomerHandoff,
  type HandoffMessage,
  type HandoffPriority,
  type HandoffTicket,
  type Language,
  type MerchantOrderOverview,
  type MerchantProduct,
  type PendingMerchant,
  type AdminAccount,
  type AuditEvent,
  type CustomerOrder,
  type RegisterableAccountRole,
  type SourceReference,
  updateAccountStatus,
} from "./api";

type Role = "admin" | "customer" | "merchant";
type Profile = { role: Role; name: string };
type ChatMessage = {
  id: number;
  role: "customer" | "assistant";
  text: string;
  delivery?: "sending" | "sent" | "failed";
  deliveryError?: string;
  category?: ChatCategory;
  sources?: SourceReference[];
  language?: Language;
};
type MerchantView = "overview" | "products" | "handoffs" | "archive" | "settings";
type AdminView = "merchants" | "accounts" | "audit" | "settings";
type MerchantAction = "claim" | "reply" | "complete" | "release" | null;
type ProductDraft = { name: string; description: string; price: string; stock: string };
type Text = (typeof copy)[Language];

const copy = {
  zh: {
    brand: "Mira 商服",
    loginTitle: "欢迎来到智能客服中心",
    loginDescription: "选择身份登录，进入相应的服务工作台。",
    customer: "顾客",
    merchant: "商家",
    customerHint: "查询订单、咨询 AI 客服，必要时一键转人工。",
    merchantHint: "管理商品履约、认领人工会话并保存服务记录。",
    account: "用户名",
    password: "密码",
    customerPasswordHint: "顾客账号注册后可使用账号密码登录",
    merchantPasswordHint: "可使用注册商家账号，或原有管理员密码登录",
    login: "登录",
    register: "注册",
    noAccount: "还没有账号？",
    hasAccount: "已有账号？",
    createAccount: "创建账号",
    passwordHint: "密码至少 12 个字符",
    pendingApproval: "商家注册申请已提交，请等待管理员审核后再登录。",
    enterCustomer: "进入顾客端",
    enterMerchant: "登录商家端",
    settings: "设置",
    switchAccount: "切换账号",
    language: "界面语言",
    customerHome: "顾客服务",
    merchantHome: "商家工作台",
    hello: "你好，",
    welcome: "你好！我可以帮你查询订单、配送、退换货和商品信息。需要专人协助时，点击下方“转人工服务”即可。",
    orderLookup: "订单查询",
    orderDescription: "查询本项目的本地演示订单数据。",
    orderNumber: "订单号",
    query: "查询",
    querying: "查询中…",
    orderPlaceholder: "例如：ORD-100001",
    askAnything: "输入你的问题",
    send: "发送",
    sending: "正在回复…",
    questionPlaceholder: "例如：配送需要多久？",
    suggestions: ["配送需要多久？", "如何退货？", "旅行收纳包是什么材质？"],
    transfer: "转人工服务",
    transferring: "正在转接…",
    transferTitle: "人工服务会话",
    queued: "正在等待商家客服认领",
    claimed: "商家客服已接入",
    completed: "会话已处理完成并归档",
    ticket: "服务单",
    humanInput: "向人工客服补充问题…",
    humanSend: "发送给客服",
    waitingHuman: "当前会话已挂起，商家客服认领后可继续对话。",
    completedHuman: "本次人工服务已结束；会话记录已安全保存。",
    cancelHandoff: "取消人工服务",
    resolutionNote: "处理说明",
    rateService: "评价本次服务",
    feedbackOptional: "补充反馈（可选）",
    submitRating: "提交评价",
    releaseHandoff: "释放回服务队列",
    auditLog: "操作审计",
    agent: "商家客服",
    me: "我",
    ai: "智能客服",
    sources: "知识库来源",
    unable: "暂时无法连接客服服务，请确认后端已启动后重试。",
    dashboard: "概览",
    fulfillment: "商品履约",
    productManagement: "商品管理",
    productManagementHint: "创建和维护面向顾客销售的商品。上架后会立即显示在本页。",
    newProduct: "上架新商品",
    listingName: "商品名称",
    listingNamePlaceholder: "例如：手工皮质钥匙包",
    listingDescription: "商品描述",
    listingDescriptionPlaceholder: "简要说明商品特点、材质或使用场景",
    price: "售价（元）",
    stock: "库存数量",
    publishProduct: "上架商品",
    productPublished: "商品已上架。",
    invalidProductInput: "请填写有效的商品名称、正数售价和非负整数库存。",
    activeListings: "在售商品",
    activeListing: "在售",
    noProducts: "暂未上架商品。",
    handoffs: "人工会话",
    archive: "服务归档",
    pendingClaim: "待认领",
    inProgress: "处理中",
    completedRecords: "已归档",
    merchantReview: "商家审核",
    pendingMerchants: "待审核商家",
    noPendingMerchants: "当前没有待审核的商家账号。",
    approveMerchant: "通过审核",
    accountManagement: "账号管理",
    accountStatus: "账号状态",
    disableAccount: "停用账号",
    enableAccount: "恢复账号",
    accountActive: "正常",
    accountDisabled: "已停用",
    shippedGoods: "已发货商品",
    unshippedGoods: "未发货商品",
    shippedQuantity: "已发货件数",
    pendingQuantity: "待发货件数",
    quantity: "数量",
    product: "商品",
    status: "状态",
    order: "订单",
    noShipped: "暂无已发货商品",
    noPending: "暂无待发货商品",
    queueDescription: "顾客提交“转人工服务”后会立即出现在这里。",
    noQueue: "当前没有待认领的人工会话。",
    noProcessing: "你暂未认领人工会话。",
    noArchive: "暂无已完成的服务记录。",
    claim: "认领会话",
    claimedBy: "已由",
    selectedTicket: "会话详情",
    selectTicket: "从左侧选择一条会话查看内容",
    replyPlaceholder: "输入给顾客的回复…",
    reply: "回复",
    complete: "完成并归档",
    transcript: "会话记录",
    refresh: "刷新",
    loading: "加载中…",
    logoutFailed: "退出商家会话时发生错误。",
    shipped: "已发货",
    delivered: "已送达",
    processing: "处理中",
    roleCustomer: "顾客账号",
    roleMerchant: "商家账号",
  },
  en: {
    brand: "Mira Service",
    loginTitle: "Welcome to the service center",
    loginDescription: "Choose your role to enter the workspace built for you.",
    customer: "Customer",
    merchant: "Merchant",
    customerHint: "Check orders, ask AI support, or request a human agent.",
    merchantHint: "Manage fulfillment, claim human chats, and archive records.",
    account: "Username",
    password: "Password",
    customerPasswordHint: "Sign in with your account after registering",
    merchantPasswordHint: "Use a registered merchant account or the existing administrator password",
    login: "Sign in",
    register: "Register",
    noAccount: "No account yet?",
    hasAccount: "Already have an account?",
    createAccount: "Create account",
    passwordHint: "Password must be at least 12 characters",
    pendingApproval: "Your merchant registration was submitted. Please wait for administrator approval before signing in.",
    enterCustomer: "Enter customer portal",
    enterMerchant: "Sign in to merchant portal",
    settings: "Settings",
    switchAccount: "Switch account",
    language: "Display language",
    customerHome: "Customer support",
    merchantHome: "Merchant workspace",
    hello: "Hello, ",
    welcome: "Hello! I can help with orders, shipping, returns, and product information. Choose “Human support” whenever you need a specialist.",
    orderLookup: "Order lookup",
    orderDescription: "Looks up local demonstration order data in this project.",
    orderNumber: "Order number",
    query: "Check",
    querying: "Checking…",
    orderPlaceholder: "For example: ORD-100001",
    askAnything: "Ask a question",
    send: "Send",
    sending: "Replying…",
    questionPlaceholder: "For example: How long does delivery take?",
    suggestions: ["How long does delivery take?", "How do I return an item?", "What is the travel organizer made of?"],
    transfer: "Human support",
    transferring: "Connecting…",
    transferTitle: "Human support chat",
    queued: "Waiting for a merchant agent to claim this chat",
    claimed: "A merchant agent has joined",
    completed: "The chat has been resolved and archived",
    ticket: "Ticket",
    humanInput: "Add a message for the human agent…",
    humanSend: "Send to agent",
    waitingHuman: "This chat is paused until a merchant agent claims it.",
    completedHuman: "This human-support chat has ended; its record is safely archived.",
    cancelHandoff: "Cancel human support",
    resolutionNote: "Resolution note",
    rateService: "Rate this service",
    feedbackOptional: "Additional feedback (optional)",
    submitRating: "Submit rating",
    releaseHandoff: "Release to the queue",
    auditLog: "Audit trail",
    agent: "Merchant agent",
    me: "Me",
    ai: "AI support",
    sources: "Knowledge sources",
    unable: "We could not reach the support service. Please make sure the backend is running.",
    dashboard: "Overview",
    fulfillment: "Fulfillment",
    productManagement: "Products",
    productManagementHint: "Create and manage products for sale. Newly published products appear here immediately.",
    newProduct: "Publish a product",
    listingName: "Product name",
    listingNamePlaceholder: "For example: Handcrafted leather key pouch",
    listingDescription: "Description",
    listingDescriptionPlaceholder: "Briefly describe features, material, or use cases",
    price: "Price (CNY)",
    stock: "Stock",
    publishProduct: "Publish product",
    productPublished: "Product published.",
    invalidProductInput: "Enter a product name, a positive price, and a whole-number stock quantity.",
    activeListings: "Active products",
    activeListing: "Active",
    noProducts: "No products published yet.",
    handoffs: "Human chats",
    archive: "Archive",
    pendingClaim: "Unclaimed",
    inProgress: "In progress",
    completedRecords: "Archived",
    merchantReview: "Merchant approvals",
    pendingMerchants: "Pending merchants",
    noPendingMerchants: "There are no merchant accounts waiting for approval.",
    approveMerchant: "Approve",
    accountManagement: "Account management",
    accountStatus: "Account status",
    disableAccount: "Disable",
    enableAccount: "Restore",
    accountActive: "Active",
    accountDisabled: "Disabled",
    shippedGoods: "Shipped items",
    unshippedGoods: "Unshipped items",
    shippedQuantity: "Units shipped",
    pendingQuantity: "Units pending",
    quantity: "Qty.",
    product: "Product",
    status: "Status",
    order: "Order",
    noShipped: "No shipped items",
    noPending: "No unshipped items",
    queueDescription: "Chats appear here as soon as a customer requests human support.",
    noQueue: "There are no chats waiting to be claimed.",
    noProcessing: "You have not claimed any human chats.",
    noArchive: "There are no completed service records.",
    claim: "Claim chat",
    claimedBy: "Claimed by ",
    selectedTicket: "Chat details",
    selectTicket: "Select a chat on the left to view its messages",
    replyPlaceholder: "Write a reply to the customer…",
    reply: "Reply",
    complete: "Resolve & archive",
    transcript: "Conversation record",
    refresh: "Refresh",
    loading: "Loading…",
    logoutFailed: "There was a problem signing out of the merchant session.",
    shipped: "Shipped",
    delivered: "Delivered",
    processing: "Processing",
    roleCustomer: "Customer account",
    roleMerchant: "Merchant account",
  },
  ar: {
    brand: "ميرا للخدمة",
    loginTitle: "مرحبًا بك في مركز الخدمة",
    loginDescription: "اختر هويتك للدخول إلى مساحة العمل المناسبة لك.",
    customer: "عميل",
    merchant: "تاجر",
    customerHint: "تحقق من الطلبات، اسأل الدعم الذكي، أو اطلب موظف خدمة.",
    merchantHint: "أدر الشحنات، استلم المحادثات البشرية، واحفظ السجلات.",
    account: "اسم المستخدم",
    password: "كلمة المرور",
    customerPasswordHint: "سجّل الدخول باستخدام حسابك بعد التسجيل",
    merchantPasswordHint: "استخدم حساب تاجر مسجلاً أو كلمة مرور المسؤول الحالية",
    login: "تسجيل الدخول",
    register: "تسجيل",
    noAccount: "ليس لديك حساب؟",
    hasAccount: "لديك حساب بالفعل؟",
    createAccount: "إنشاء حساب",
    passwordHint: "يجب أن تتكون كلمة المرور من 12 حرفًا على الأقل",
    pendingApproval: "تم إرسال طلب تسجيل التاجر. يرجى انتظار موافقة المسؤول قبل تسجيل الدخول.",
    enterCustomer: "الدخول كعميل",
    enterMerchant: "تسجيل دخول التاجر",
    settings: "الإعدادات",
    switchAccount: "تبديل الحساب",
    language: "لغة الواجهة",
    customerHome: "خدمة العملاء",
    merchantHome: "مساحة عمل التاجر",
    hello: "مرحبًا، ",
    welcome: "مرحبًا! يمكنني المساعدة في الطلبات والشحن والإرجاع ومعلومات المنتجات. اختر «الدعم البشري» متى احتجت إلى مختص.",
    orderLookup: "البحث عن طلب",
    orderDescription: "يبحث في بيانات الطلبات التجريبية المحلية في هذا المشروع.",
    orderNumber: "رقم الطلب",
    query: "بحث",
    querying: "جارٍ البحث…",
    orderPlaceholder: "مثال: ORD-100001",
    askAnything: "اكتب سؤالك",
    send: "إرسال",
    sending: "جارٍ الرد…",
    questionPlaceholder: "مثال: كم يستغرق التوصيل؟",
    suggestions: ["كم يستغرق التوصيل؟", "كيف يمكنني إرجاع المنتج؟", "مم تصنع حقيبة السفر المنظمة؟"],
    transfer: "الدعم البشري",
    transferring: "جارٍ التحويل…",
    transferTitle: "محادثة الدعم البشري",
    queued: "بانتظار موظف من التاجر لاستلام المحادثة",
    claimed: "انضم موظف من التاجر إلى المحادثة",
    completed: "تمت معالجة المحادثة وحفظها",
    ticket: "التذكرة",
    humanInput: "أضف رسالة لموظف الخدمة…",
    humanSend: "إرسال للموظف",
    waitingHuman: "هذه المحادثة معلقة حتى يستلمها موظف من التاجر.",
    completedHuman: "انتهت خدمة الدعم البشري؛ وتم حفظ سجل المحادثة بأمان.",
    cancelHandoff: "إلغاء الدعم البشري",
    resolutionNote: "ملاحظة المعالجة",
    rateService: "قيّم هذه الخدمة",
    feedbackOptional: "ملاحظات إضافية (اختياري)",
    submitRating: "إرسال التقييم",
    releaseHandoff: "إعادة إلى قائمة الانتظار",
    auditLog: "سجل التدقيق",
    agent: "موظف التاجر",
    me: "أنا",
    ai: "الدعم الذكي",
    sources: "مصادر المعرفة",
    unable: "تعذر الاتصال بخدمة الدعم. يرجى التأكد من تشغيل الخادم الخلفي.",
    dashboard: "نظرة عامة",
    fulfillment: "التنفيذ",
    productManagement: "إدارة المنتجات",
    productManagementHint: "أنشئ وأدر المنتجات المعروضة للبيع. تظهر المنتجات المنشورة هنا فورًا.",
    newProduct: "نشر منتج جديد",
    listingName: "اسم المنتج",
    listingNamePlaceholder: "مثال: حافظة مفاتيح جلدية يدوية",
    listingDescription: "وصف المنتج",
    listingDescriptionPlaceholder: "اشرح بإيجاز المزايا أو المادة أو الاستخدامات",
    price: "السعر (يوان صيني)",
    stock: "المخزون",
    publishProduct: "نشر المنتج",
    productPublished: "تم نشر المنتج.",
    invalidProductInput: "أدخل اسم المنتج وسعرًا موجبًا وكمية مخزون صحيحة غير سالبة.",
    activeListings: "المنتجات المعروضة",
    activeListing: "معروض",
    noProducts: "لم تُنشر أي منتجات بعد.",
    handoffs: "المحادثات البشرية",
    archive: "الأرشيف",
    pendingClaim: "بانتظار الاستلام",
    inProgress: "قيد المعالجة",
    completedRecords: "مؤرشفة",
    merchantReview: "موافقات التجار",
    pendingMerchants: "التجار بانتظار المراجعة",
    noPendingMerchants: "لا توجد حسابات تجار بانتظار الموافقة.",
    approveMerchant: "موافقة",
    accountManagement: "إدارة الحسابات",
    accountStatus: "حالة الحساب",
    disableAccount: "تعطيل الحساب",
    enableAccount: "استعادة الحساب",
    accountActive: "نشط",
    accountDisabled: "معطل",
    shippedGoods: "المنتجات المشحونة",
    unshippedGoods: "المنتجات غير المشحونة",
    shippedQuantity: "الوحدات المشحونة",
    pendingQuantity: "الوحدات قيد الانتظار",
    quantity: "الكمية",
    product: "المنتج",
    status: "الحالة",
    order: "الطلب",
    noShipped: "لا توجد منتجات مشحونة",
    noPending: "لا توجد منتجات غير مشحونة",
    queueDescription: "تظهر المحادثات هنا فور طلب العميل للدعم البشري.",
    noQueue: "لا توجد محادثات بانتظار الاستلام.",
    noProcessing: "لم تستلم أي محادثة بشرية بعد.",
    noArchive: "لا توجد سجلات خدمة مكتملة.",
    claim: "استلام المحادثة",
    claimedBy: "استلمها ",
    selectedTicket: "تفاصيل المحادثة",
    selectTicket: "اختر محادثة من القائمة لعرض رسائلها",
    replyPlaceholder: "اكتب ردًا للعميل…",
    reply: "رد",
    complete: "إنهاء وأرشفة",
    transcript: "سجل المحادثة",
    refresh: "تحديث",
    loading: "جارٍ التحميل…",
    logoutFailed: "حدثت مشكلة أثناء تسجيل خروج التاجر.",
    shipped: "تم الشحن",
    delivered: "تم التسليم",
    processing: "قيد المعالجة",
    roleCustomer: "حساب العميل",
    roleMerchant: "حساب التاجر",
  },
} as const;

function createSessionId() {
  return globalThis.crypto?.randomUUID?.() ?? `session-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function orderStatus(status: string, language: Language) {
  const text = copy[language];
  if (status === "已发货") return text.shipped;
  if (status === "已送达") return text.delivered;
  if (status === "处理中") return text.processing;
  return status;
}

const productTranslations: Record<string, Partial<Record<Language, string>>> = {
  "旅行收纳包": { en: "Travel organizer", ar: "حقيبة تنظيم السفر" },
  "65W 氮化镓充电器": { en: "65W GaN charger", ar: "شاحن GaN بقدرة 65 واط" },
  "降噪蓝牙耳机": { en: "Noise-cancelling Bluetooth earbuds", ar: "سماعات بلوتوث مانعة للضوضاء" },
  "智能保温杯": { en: "Smart insulated tumbler", ar: "كوب حراري ذكي" },
};

function productName(name: string, language: Language) {
  return language === "zh" ? name : productTranslations[name]?.[language] ?? name;
}

function formatProductPrice(priceCents: number, language: Language) {
  const locale = language === "zh" ? "zh-CN" : language === "ar" ? "ar" : "en-GB";
  return new Intl.NumberFormat(locale, { style: "currency", currency: "CNY" }).format(priceCents / 100);
}

function formatTimestamp(value: string, language: Language) {
  if (!value) return "";
  const locale = language === "zh" ? "zh-CN" : language === "ar" ? "ar" : "en-GB";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit" }).format(date);
}

function handoffStatus(status: CustomerHandoff["status"], language: Language) {
  if (status === "cancelled") return language === "zh" ? "已由顾客取消" : language === "ar" ? "ألغاه العميل" : "Cancelled by customer";
  if (status === "expired") return language === "zh" ? "已超时，等待后续处理" : language === "ar" ? "انتهت المهلة بانتظار المتابعة" : "SLA overdue";
  return copy[language][status];
}

function handoffPriorityLabel(priority: HandoffPriority, language: Language) {
  if (language === "zh") return priority === "high" ? "紧急" : "一般";
  if (language === "ar") return priority === "high" ? "عاجل" : "عادي";
  return priority === "high" ? "Urgent" : "Standard";
}

function slaLabel(language: Language) {
  if (language === "zh") return "预计首响";
  if (language === "ar") return "الرد الأول المتوقع";
  return "Target first reply";
}

function roleLabel(role: Role, language: Language) {
  if (role === "admin") return language === "zh" ? "管理员" : language === "ar" ? "المسؤول" : "Administrator";
  return role === "customer" ? copy[language].customer : copy[language].merchant;
}

function roleHint(role: Role, language: Language) {
  if (role === "admin") {
    return language === "zh"
      ? "审核商家注册申请并管理账号状态；管理员不能处理商家订单或人工会话。"
      : language === "ar"
        ? "راجع طلبات التجار وأدر حالة الحسابات؛ لا يدير المسؤول الطلبات أو محادثات التجار."
        : "Review merchant applications and manage accounts. Administrators do not access merchant orders or chats.";
  }
  return role === "customer" ? copy[language].customerHint : copy[language].merchantHint;
}

function realtimeStatus(transport: "live" | "reconnecting" | "fallback", language: Language) {
  if (transport === "live") return language === "zh" ? "实时更新已连接" : language === "ar" ? "التحديثات الفورية متصلة" : "Live updates connected";
  if (transport === "reconnecting") return language === "zh" ? "正在连接实时更新…" : language === "ar" ? "جارٍ الاتصال بالتحديثات الفورية…" : "Connecting live updates…";
  return language === "zh" ? "实时更新暂不可用，正在每 15 秒同步" : language === "ar" ? "التحديثات الفورية غير متاحة؛ تتم المزامنة كل 15 ثانية" : "Live updates unavailable; syncing every 15 seconds";
}

function noEligibleOrderHint(language: Language) {
  return language === "zh" ? "人工服务需要关联您的订单，以便安全地转给对应商家。当前没有可关联订单。" : language === "ar" ? "يتطلب الدعم البشري ربط أحد طلباتك لتوجيهه بأمان إلى التاجر الصحيح. لا توجد طلبات متاحة للربط." : "Human support must be linked to one of your orders so it can be routed securely to the right merchant. No eligible order is available.";
}

function messageDeliveryLabel(delivery: ChatMessage["delivery"], language: Language) {
  if (delivery === "sending") return language === "zh" ? "发送中…" : language === "ar" ? "جارٍ الإرسال…" : "Sending…";
  if (delivery === "failed") return language === "zh" ? "发送失败" : language === "ar" ? "تعذر الإرسال" : "Could not send";
  return "";
}

function retryLabel(language: Language) {
  return language === "zh" ? "重试" : language === "ar" ? "إعادة المحاولة" : "Retry";
}

function newMessagesLabel(language: Language) {
  return language === "zh" ? "有新消息，查看最新内容" : language === "ar" ? "هناك رسائل جديدة؛ اعرض الأحدث" : "New messages — view latest";
}

function lastUpdatedLabel(value: string, language: Language) {
  const time = formatTimestamp(value, language);
  if (!time) return "";
  return language === "zh" ? `最近同步：${time}` : language === "ar" ? `آخر مزامنة: ${time}` : `Last synced: ${time}`;
}

function scrollToBottom(element: HTMLElement) {
  if (typeof element.scrollTo === "function") {
    element.scrollTo({ top: element.scrollHeight, behavior: "smooth" });
    return;
  }
  element.scrollTop = element.scrollHeight;
}

function LanguageSettings({
  language,
  onLanguage,
  onSwitchAccount,
}: {
  language: Language;
  onLanguage: (language: Language) => void;
  onSwitchAccount: () => void;
}) {
  const text = copy[language];
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [isUpdatingPassword, setIsUpdatingPassword] = useState(false);

  async function submitPassword(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!currentPassword || newPassword.length < 12 || isUpdatingPassword) return;
    setIsUpdatingPassword(true);
    setPasswordError("");
    try {
      await changeAccountPassword(currentPassword, newPassword);
      onSwitchAccount();
    } catch (reason) {
      setPasswordError(reason instanceof Error ? reason.message : text.unable);
    } finally {
      setIsUpdatingPassword(false);
    }
  }

  return (
    <section className="settings-card">
      <div>
        <p className="section-kicker">⌘</p>
        <h2>{text.settings}</h2>
      </div>
      <label>
        {text.language}
        <select value={language} onChange={(event) => onLanguage(event.target.value as Language)}>
          <option value="zh">简体中文</option>
          <option value="en">English</option>
          <option value="ar">العربية</option>
        </select>
      </label>
      <button className="button button--ghost" type="button" onClick={onSwitchAccount}>
        {text.switchAccount}
      </button>
      <form className="settings-password" onSubmit={submitPassword}>
        <label>{language === "zh" ? "修改密码" : language === "ar" ? "تغيير كلمة المرور" : "Change password"}<input type="password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} placeholder={language === "zh" ? "当前密码" : language === "ar" ? "كلمة المرور الحالية" : "Current password"} autoComplete="current-password" maxLength={256} /></label>
        <label>{language === "zh" ? "新密码（至少 12 位）" : language === "ar" ? "كلمة مرور جديدة (12 أحرف على الأقل)" : "New password (12+ characters)"}<input type="password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} placeholder={language === "zh" ? "修改后将退出所有设备" : language === "ar" ? "سيتم تسجيل الخروج من كل الأجهزة" : "All devices will be signed out"} autoComplete="new-password" maxLength={256} /></label>
        {passwordError ? <p className="form-error" role="alert">{passwordError}</p> : null}
        <button className="button button--ghost" type="submit" disabled={!currentPassword || newPassword.length < 12 || isUpdatingPassword}>{isUpdatingPassword ? text.loading : language === "zh" ? "更新并退出全部设备" : language === "ar" ? "تحديث وتسجيل الخروج من كل الأجهزة" : "Update and sign out everywhere"}</button>
      </form>
    </section>
  );
}

function LoginScreen({
  language,
  onLanguage,
  onLogin,
  onRegister,
}: {
  language: Language;
  onLanguage: (language: Language) => void;
  onLogin: (profile: Profile, password: string, mfaCode?: string) => Promise<void>;
  onRegister: (profile: { role: RegisterableAccountRole; name: string }, password: string) => Promise<"pending" | void>;
}) {
  const [role, setRole] = useState<Role>("customer");
  const [mode, setMode] = useState<"login" | "register">("login");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const text = copy[language];

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || !password || isSubmitting) return;
    setIsSubmitting(true);
    setError("");
    setNotice("");
    try {
      const result = mode === "register"
        ? await onRegister({ role: role as RegisterableAccountRole, name: name.trim() }, password)
        : await onLogin({ role, name: name.trim() }, password, mfaCode);
      if (result === "pending") setNotice(text.pendingApproval);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : text.unable);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="login-shell" dir={language === "ar" ? "rtl" : "ltr"}>
      <section className="login-hero">
        <div className="brand"><span className="brand-mark">M</span>{text.brand}</div>
        <p className="section-kicker">INTELLIGENT COMMERCE CARE</p>
        <h1>{text.loginTitle}</h1>
        <p>{text.loginDescription}</p>
        <div className="hero-orbit hero-orbit--one" />
        <div className="hero-orbit hero-orbit--two" />
        <div className="hero-card">
          <span>✦</span>
          <div><strong>{text.customer}</strong><small>{text.customerHint}</small></div>
        </div>
        <div className="hero-card hero-card--offset">
          <span>◫</span>
          <div><strong>{text.merchant}</strong><small>{text.merchantHint}</small></div>
        </div>
      </section>
      <section className="login-panel">
        <div className="language-inline">
          <select aria-label={text.language} value={language} onChange={(event) => onLanguage(event.target.value as Language)}>
            <option value="zh">中文</option><option value="en">EN</option><option value="ar">العربية</option>
          </select>
        </div>
        <div className="login-form-wrap">
          <p className="section-kicker">WELCOME</p>
          <h2>{text.loginTitle}</h2>
          <div className="auth-mode-toggle" aria-label={language === "zh" ? "账号操作" : language === "ar" ? "إجراء الحساب" : "Account action"}>
            <button className={mode === "login" ? "is-active" : ""} type="button" aria-pressed={mode === "login"} onClick={() => setMode("login")}>{text.login}</button>
            <button className={mode === "register" ? "is-active" : ""} type="button" aria-pressed={mode === "register"} onClick={() => { setMode("register"); if (role === "admin") setRole("customer"); }}>{text.register}</button>
          </div>
          <div className="role-toggle" aria-label={language === "zh" ? "登录身份" : language === "ar" ? "دور تسجيل الدخول" : "Sign-in role"}>
            {(["customer", "merchant"] as Role[]).map((item) => (
              <button key={item} type="button" aria-pressed={role === item} className={role === item ? "is-active" : ""} onClick={() => setRole(item)}>
                <span>{item === "customer" ? "◌" : "▦"}</span>{item === "customer" ? text.customer : text.merchant}
              </button>
            ))}
            {mode === "login" ? <button type="button" aria-pressed={role === "admin"} className={role === "admin" ? "is-active" : ""} onClick={() => setRole("admin")}><span>◆</span>{roleLabel("admin", language)}</button> : null}
          </div>
          <p className="role-note">{roleHint(role, language)}</p>
          <form onSubmit={submit}>
            <label>{text.account}<input value={name} onChange={(event) => setName(event.target.value)} autoComplete="username" maxLength={64} /></label>
            <label>{text.password}<input type="password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" maxLength={256} /></label>
            {mode === "login" && role === "admin" ? <label>{language === "zh" ? "管理员双重验证代码" : language === "ar" ? "رمز التحقق الثنائي للمسؤول" : "Administrator MFA code"}<input inputMode="numeric" value={mfaCode} onChange={(event) => setMfaCode(event.target.value.replace(/\D/g, "").slice(0, 6))} placeholder={language === "zh" ? "已启用 MFA 时必填" : language === "ar" ? "مطلوب عند تفعيل MFA" : "Required when MFA is enabled"} autoComplete="one-time-code" /></label> : null}
            <p className="field-hint">{text.passwordHint}</p>
            {mode === "login" && role === "admin" ? <p className="field-hint">{language === "zh" ? "管理员是独立身份，只可登录，不能通过注册页创建。" : language === "ar" ? "المسؤول دور مستقل لتسجيل الدخول فقط ولا يمكن إنشاؤه من صفحة التسجيل." : "Administrator is a separate sign-in-only role and cannot be created on this registration page."}</p> : null}
            {notice ? <p className="form-notice" role="status">{notice}</p> : null}
            {error ? <p className="form-error" role="alert">{error}</p> : null}
            <button className="button button--primary button--wide" disabled={!name.trim() || !password || isSubmitting} type="submit">
              {isSubmitting ? text.loading : mode === "register" ? text.createAccount : role === "customer" ? text.enterCustomer : role === "merchant" ? text.enterMerchant : roleLabel("admin", language)}<span>→</span>
            </button>
            <p className="auth-switch-note">{mode === "login" ? text.noAccount : text.hasAccount} <button type="button" onClick={() => setMode(mode === "login" ? "register" : "login")}>{mode === "login" ? text.register : text.login}</button></p>
          </form>
        </div>
      </section>
    </main>
  );
}

function CustomerPortal({
  profile,
  language,
  onLanguage,
  onSwitchAccount,
}: {
  profile: Profile;
  language: Language;
  onLanguage: (language: Language) => void;
  onSwitchAccount: () => void;
}) {
  const text = copy[language];
  const [sessionId] = useState(createSessionId);
  const [messages, setMessages] = useState<ChatMessage[]>([{ id: 1, role: "assistant", text: text.welcome, language }]);
  const messageId = useRef(2);
  const chatHistoryRef = useRef<HTMLOListElement>(null);
  const latestChatMessageId = useRef<number | null>(null);
  const shouldAutoScrollChat = useRef(true);
  const [question, setQuestion] = useState("");
  const [orderNumber, setOrderNumber] = useState("");
  const [isSending, setIsSending] = useState(false);
  const [isLookingUp, setIsLookingUp] = useState(false);
  const [isTransferring, setIsTransferring] = useState(false);
  const [handoffPriority, setHandoffPriority] = useState<HandoffPriority>("normal");
  const [customerOrders, setCustomerOrders] = useState<CustomerOrder[]>([]);
  const [selectedOrderNumber, setSelectedOrderNumber] = useState("");
  const [handoff, setHandoff] = useState<CustomerHandoff | null>(null);
  const [customerHandoffs, setCustomerHandoffs] = useState<CustomerHandoff[]>([]);
  const [humanQuestion, setHumanQuestion] = useState("");
  const [customerRating, setCustomerRating] = useState("5");
  const [customerFeedback, setCustomerFeedback] = useState("");
  const [error, setError] = useState("");
  const [handoffSocketConnected, setHandoffSocketConnected] = useState(false);
  const [handoffSocketRetry, setHandoffSocketRetry] = useState(0);
  const [handoffTransport, setHandoffTransport] = useState<"live" | "reconnecting" | "fallback">("reconnecting");
  const [handoffUpdatedAt, setHandoffUpdatedAt] = useState("");
  const [hasUnreadChat, setHasUnreadChat] = useState(false);

  useEffect(() => {
    const loadOrders = async () => {
      try {
        const orders = await getCustomerOrders(language);
        setCustomerOrders(orders);
        setSelectedOrderNumber((current) => current || orders[0]?.order_number || "");
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : text.unable);
      }
    };
    void loadOrders();
  }, [language]);

  useEffect(() => {
    const restoreHandoffs = async () => {
      try {
        const handoffs = await getCustomerHandoffs();
        setCustomerHandoffs(handoffs);
        setHandoff((current) => current ?? handoffs.find((item) => item.status === "queued" || item.status === "claimed") ?? handoffs[0] ?? null);
        setHandoffUpdatedAt(new Date().toISOString());
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : text.unable);
      }
    };
    void restoreHandoffs();
  }, []);

  function addMessage(message: Omit<ChatMessage, "id">) {
    const nextMessage = { ...message, id: messageId.current++ };
    setMessages((current) => [...current, nextMessage]);
    return nextMessage;
  }

  function updateMessage(id: number, update: Partial<ChatMessage>) {
    setMessages((current) => current.map((message) => message.id === id ? { ...message, ...update } : message));
  }

  function scrollChatToLatest() {
    const history = chatHistoryRef.current;
    if (!history) return;
    shouldAutoScrollChat.current = true;
    scrollToBottom(history);
    setHasUnreadChat(false);
  }

  function handleChatScroll() {
    const history = chatHistoryRef.current;
    if (!history) return;
    shouldAutoScrollChat.current = history.scrollHeight - history.scrollTop - history.clientHeight < 40;
    if (shouldAutoScrollChat.current) setHasUnreadChat(false);
  }

  useEffect(() => {
    const latestId = messages.at(-1)?.id ?? null;
    if (latestId === latestChatMessageId.current) return;
    latestChatMessageId.current = latestId;
    const history = chatHistoryRef.current;
    if (!history) return;
    if (shouldAutoScrollChat.current) {
      scrollToBottom(history);
    } else {
      setHasUnreadChat(true);
    }
  }, [messages]);

  useEffect(() => {
    if (!handoff || !["queued", "claimed"].includes(handoff.status) || handoffSocketConnected) return;
    const refresh = async () => {
      try {
        const updated = await getCustomerHandoff(handoff.ticket_id);
        setHandoff(updated);
        setCustomerHandoffs((current) => current.map((item) => item.ticket_id === updated.ticket_id ? updated : item));
        setHandoffUpdatedAt(new Date().toISOString());
      } catch { /* keep current UI available */ }
    };
    const timer = window.setInterval(refresh, 15000);
    return () => window.clearInterval(timer);
  }, [handoff?.ticket_id, handoff?.status]);

  useEffect(() => {
    if (!handoff || !["queued", "claimed"].includes(handoff.status)) return;
    let retryTimer: number | undefined;
    let disposed = false;
    setHandoffTransport("reconnecting");
    const socket = new WebSocket(getCustomerHandoffSocketUrl(handoff.ticket_id));
    socket.onopen = () => {
      setHandoffSocketConnected(true);
      setHandoffTransport("live");
    };
    socket.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data) as { type: string; data?: CustomerHandoff };
        if (payload.type === "handoff_update" && payload.data) {
          setHandoff(payload.data);
          setCustomerHandoffs((current) => current.map((item) => item.ticket_id === payload.data?.ticket_id ? payload.data! : item));
          setHandoffUpdatedAt(new Date().toISOString());
        }
      } catch { /* polling remains available if a malformed event is received */ }
    };
    socket.onclose = () => {
      setHandoffSocketConnected(false);
      setHandoffTransport("fallback");
      if (!disposed) retryTimer = window.setTimeout(() => setHandoffSocketRetry((value) => value + 1), 5000);
    };
    socket.onerror = () => {
      setHandoffSocketConnected(false);
      setHandoffTransport("fallback");
    };
    return () => {
      disposed = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      socket.close();
    };
  }, [handoff?.ticket_id, handoff?.status, handoffSocketRetry]);

  async function requestChatReply(message: ChatMessage) {
    setIsSending(true);
    setError("");
    try {
      const response = await askChat(message.text, sessionId);
      updateMessage(message.id, { delivery: "sent", deliveryError: undefined });
      addMessage({ role: "assistant", text: response.answer, category: response.category, sources: response.sources, language: response.language, delivery: "sent" });
    } catch (reason) {
      const errorMessage = reason instanceof Error ? reason.message : text.unable;
      updateMessage(message.id, { delivery: "failed", deliveryError: errorMessage });
    } finally {
      setIsSending(false);
    }
  }

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = question.trim();
    if (!value || isSending) return;
    const message = addMessage({ role: "customer", text: value, language, delivery: "sending" });
    setQuestion("");
    await requestChatReply(message);
  }

  async function retryChatMessage(id: number) {
    if (isSending) return;
    const message = messages.find((item) => item.id === id && item.role === "customer" && item.delivery === "failed");
    if (!message) return;
    updateMessage(id, { delivery: "sending", deliveryError: undefined });
    await requestChatReply({ ...message, delivery: "sending", deliveryError: undefined });
  }

  async function submitOrder(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = orderNumber.trim();
    if (!value || isLookingUp) return;
    setIsLookingUp(true);
    setError("");
    try {
      const order = await queryOrder(value, language);
      addMessage({
        role: "assistant",
        text: `${text.order} ${order.order_number} · ${orderStatus(order.status, language)} · ${order.logistics_provider} · ${order.tracking_number ?? "—"}。 ${order.advice}`,
        category: "order_lookup",
        language,
      });
      setOrderNumber("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : text.unable);
    } finally {
      setIsLookingUp(false);
    }
  }

  async function transferToHuman() {
    const activeHandoff = handoff && ["queued", "claimed"].includes(handoff.status) ? handoff : null;
    if (activeHandoff || isTransferring) return;
    setIsTransferring(true);
    setError("");
    try {
      const transcript = messages.slice(-40).map((message) => ({ sender_role: message.role, content: message.text }));
      const selectedOrder = customerOrders.find((order) => order.order_number === selectedOrderNumber);
      if (!selectedOrder) throw new Error(language === "zh" ? "请选择需要处理的订单。" : language === "ar" ? "يرجى اختيار الطلب المطلوب معالجته." : "Choose the order that needs support.");
      const created = await createCustomerHandoff(selectedOrder.order_number, selectedOrder.merchant_username, language, transcript, handoffPriority);
      setHandoff(created);
      setCustomerHandoffs((current) => [created, ...current]);
      setHandoffUpdatedAt(new Date().toISOString());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : text.unable);
    } finally {
      setIsTransferring(false);
    }
  }

  async function submitHumanMessage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = humanQuestion.trim();
    if (!handoff || handoff.status !== "claimed" || !value) return;
    setError("");
    try {
      await sendCustomerHandoffMessage(handoff.ticket_id, value);
      setHumanQuestion("");
      const updated = await getCustomerHandoff(handoff.ticket_id);
      setHandoff(updated);
      setCustomerHandoffs((current) => current.map((item) => item.ticket_id === updated.ticket_id ? updated : item));
      setHandoffUpdatedAt(new Date().toISOString());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : text.unable);
    }
  }

  async function cancelHandoff() {
    if (!handoff || !["queued", "claimed"].includes(handoff.status)) return;
    try {
      const updated = await cancelCustomerHandoff(handoff.ticket_id);
      setHandoff(updated);
      setCustomerHandoffs((current) => current.map((item) => item.ticket_id === updated.ticket_id ? updated : item));
      setHandoffUpdatedAt(new Date().toISOString());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : text.unable);
    }
  }

  async function submitRating(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!handoff || handoff.status !== "completed") return;
    try {
      const updated = await rateCustomerHandoff(handoff.ticket_id, Number(customerRating), customerFeedback.trim());
      setHandoff(updated);
      setCustomerHandoffs((current) => current.map((item) => item.ticket_id === updated.ticket_id ? updated : item));
      setHandoffUpdatedAt(new Date().toISOString());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : text.unable);
    }
  }

  const hasActiveHandoff = Boolean(handoff && ["queued", "claimed"].includes(handoff.status));

  return (
    <main className="portal-shell" dir={language === "ar" ? "rtl" : "ltr"}>
      <header className="topbar">
        <div className="brand"><span className="brand-mark">M</span>{text.brand}</div>
        <div className="topbar-title"><span className="presence-dot" />{text.customerHome}</div>
        <div className="account-chip"><span className="avatar">{profile.name.slice(0, 1).toUpperCase()}</span><span>{profile.name}</span></div>
      </header>
      <section className="portal-content customer-layout">
        <aside className="customer-aside">
          <div className="welcome-card"><span className="support-glyph">✦</span><p>{text.hello}<strong>{profile.name}</strong></p><small>{text.customerHome}</small></div>
          <LanguageSettings language={language} onLanguage={onLanguage} onSwitchAccount={onSwitchAccount} />
        </aside>
        <section className="customer-main">
          <div className="customer-heading"><div><p className="section-kicker">ASSISTED SUPPORT</p><h1>{text.customerHome}</h1><p>{text.welcome}</p></div><div className="handoff-actions">
            {hasActiveHandoff ? <div className={`connection-status connection-status--${handoffTransport}`} role="status"><span className="connection-status__dot" /> <div><strong>{realtimeStatus(handoffTransport, language)}</strong>{handoffUpdatedAt ? <small>{lastUpdatedLabel(handoffUpdatedAt, language)}</small> : null}</div></div> : null}
            <label><span>{language === "zh" ? "服务优先级" : language === "ar" ? "أولوية الخدمة" : "Service priority"}</span><select value={handoffPriority} onChange={(event) => setHandoffPriority(event.target.value as HandoffPriority)} disabled={hasActiveHandoff || isTransferring}><option value="normal">{handoffPriorityLabel("normal", language)}</option><option value="high">{handoffPriorityLabel("high", language)}</option></select></label>
            <button className="button button--human" type="button" onClick={transferToHuman} disabled={hasActiveHandoff || isTransferring || !selectedOrderNumber} aria-describedby={!selectedOrderNumber ? "handoff-order-help" : undefined}>{isTransferring ? text.transferring : hasActiveHandoff ? handoffStatus(handoff!.status, language) : text.transfer}</button>
          </div></div>
          <section className="order-card">
            <div><span className="icon-tile">⇄</span><div><h2>{language === "zh" ? "我的订单与商家" : language === "ar" ? "طلباتي والتجار" : "My orders & merchants"}</h2><p>{language === "zh" ? "每位顾客都可从不同商家购买，并将人工服务准确转给对应商家。" : language === "ar" ? "يمكن لكل عميل الشراء من تجار مختلفين وتحويل الدعم البشري إلى التاجر الصحيح." : "Each customer can buy from multiple merchants and route human support to the right one."}</p></div></div>
            <label>{language === "zh" ? "转人工服务关联订单" : language === "ar" ? "الطلب المرتبط بالدعم البشري" : "Order for human support"}<select value={selectedOrderNumber} onChange={(event) => setSelectedOrderNumber(event.target.value)} disabled={hasActiveHandoff || isTransferring || customerOrders.length === 0} aria-describedby="handoff-order-help">{customerOrders.length ? customerOrders.map((order) => <option value={order.order_number} key={order.order_number}>{order.order_number} · {order.merchant_username}</option>) : <option value="">{language === "zh" ? "暂无可关联订单" : language === "ar" ? "لا توجد طلبات متاحة" : "No eligible orders"}</option>}</select></label>
            <p className={customerOrders.length ? "field-hint" : "form-notice"} id="handoff-order-help" role={customerOrders.length ? undefined : "status"}>{customerOrders.length ? (language === "zh" ? "工单会自动发送至该订单所属商家；服务完成后可再次创建新工单。" : language === "ar" ? "سيُرسل الطلب تلقائيًا إلى تاجر هذا الطلب، ويمكن إنشاء طلب جديد بعد الإكمال." : "The ticket is routed to this order's merchant. You can create another one after completion.") : noEligibleOrderHint(language)}</p>
          </section>
          <section className="order-card">
            <div><span className="icon-tile">⌕</span><div><h2>{text.orderLookup}</h2><p>{text.orderDescription}</p></div></div>
            <form onSubmit={submitOrder}><label>{text.orderNumber}<div className="input-row"><input value={orderNumber} onChange={(event) => setOrderNumber(event.target.value)} placeholder={text.orderPlaceholder} disabled={isLookingUp} maxLength={32} /><button className="button button--dark" disabled={isLookingUp || !orderNumber.trim()}>{isLookingUp ? text.querying : text.query}</button></div></label></form>
          </section>
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          <section className="conversation-card">
            <div className="conversation-title"><div><span className="avatar avatar--ai">✦</span><strong>{text.ai}</strong><small>{language === "zh" ? "订单与售后咨询" : language === "ar" ? "استشارات الطلبات وما بعد البيع" : "Orders and after-sales support"}</small></div><span className="chat-tag">AI</span></div>
            <ol className="chat-history" ref={chatHistoryRef} onScroll={handleChatScroll} aria-label={language === "zh" ? "与智能客服的对话" : language === "ar" ? "المحادثة مع الدعم الذكي" : "Chat with AI support"} aria-live="polite" aria-relevant="additions text">
              {messages.map((message) => <li className={`bubble bubble--${message.role}${message.delivery === "failed" ? " bubble--failed" : ""}`} key={message.id}><span>{message.role === "customer" ? text.me : text.ai}</span><p>{message.text}</p>{message.delivery && message.delivery !== "sent" ? <div className="message-delivery" role="status"><small>{message.deliveryError || messageDeliveryLabel(message.delivery, language)}</small>{message.delivery === "failed" ? <button type="button" onClick={() => void retryChatMessage(message.id)} disabled={isSending}>{retryLabel(language)}</button> : null}</div> : null}{message.sources?.length ? <details><summary>{text.sources}</summary><ul className="source-list">{message.sources.map((source) => <li key={`${source.path}-${source.section}`}>{source.source_url ? <a href={source.source_url} target="_blank" rel="noreferrer">{source.title} · {source.section}</a> : <span>{source.title} · {source.section}</span>}</li>)}</ul></details> : null}</li>)}
              {isSending ? <li className="bubble bubble--assistant"><span>{text.ai}</span><p className="typing">{text.sending}</p></li> : null}
            </ol>
            {hasUnreadChat ? <button className="new-messages-button" type="button" onClick={scrollChatToLatest}>{newMessagesLabel(language)}</button> : null}
            {customerHandoffs.length > 1 ? <label className="field-hint">{language === "zh" ? "选择历史人工服务" : language === "ar" ? "اختر خدمة بشرية سابقة" : "Select a previous human-support chat"}<select value={handoff?.ticket_id ?? ""} onChange={(event) => setHandoff(customerHandoffs.find((item) => item.ticket_id === event.target.value) ?? null)}>{customerHandoffs.map((item) => <option value={item.ticket_id} key={item.ticket_id}>{item.ticket_id} · {handoffStatus(item.status, language)}</option>)}</select></label> : null}
            {handoff ? (
              <section className="human-card">
                <div className="human-card__head"><div><span className="icon-tile icon-tile--warm">♙</span><strong>{text.transferTitle}</strong><small>{text.ticket} {handoff.ticket_id} · {handoffPriorityLabel(handoff.priority, language)} · {slaLabel(language)} {formatTimestamp(handoff.sla_due_at, language)}</small></div><span className={`status-pill status-pill--${handoff.status}`}>{handoffStatus(handoff.status, language)}</span></div>
                <div className="human-history">
                  {handoff.messages.map((message) => <div className={`human-message human-message--${message.sender_role}`} key={message.message_id}><span>{message.sender_role === "merchant" ? text.agent : message.sender_role === "assistant" ? text.ai : text.me} · {formatTimestamp(message.created_at, language)}</span><p>{message.content}</p></div>)}
                </div>
                {handoff.status === "claimed" ? <><form className="chat-form" onSubmit={submitHumanMessage}><input value={humanQuestion} onChange={(event) => setHumanQuestion(event.target.value)} placeholder={text.humanInput} maxLength={500} /><button className="button button--primary" disabled={!humanQuestion.trim()}>{text.humanSend}</button></form><button className="button button--ghost lifecycle-action" type="button" onClick={() => void cancelHandoff()}>{text.cancelHandoff}</button></> : handoff.status === "queued" ? <><p className="handoff-note">{text.waitingHuman}</p><button className="button button--ghost lifecycle-action" type="button" onClick={() => void cancelHandoff()}>{text.cancelHandoff}</button></> : handoff.status === "completed" ? <div className="handoff-outcome"><p className="handoff-note">{text.completedHuman}{handoff.resolution_note ? ` ${text.resolutionNote}: ${handoff.resolution_note}` : ""}</p>{handoff.customer_rating ? <p className="handoff-note">{text.rateService}: {handoff.customer_rating}/5{handoff.customer_feedback ? ` · ${handoff.customer_feedback}` : ""}</p> : <form className="rating-form" onSubmit={submitRating}><label>{text.rateService}<select value={customerRating} onChange={(event) => setCustomerRating(event.target.value)}>{[5, 4, 3, 2, 1].map((rating) => <option value={rating} key={rating}>{rating}/5</option>)}</select></label><input value={customerFeedback} onChange={(event) => setCustomerFeedback(event.target.value)} placeholder={text.feedbackOptional} maxLength={500} /><button className="button button--primary" type="submit">{text.submitRating}</button></form>}</div> : <p className="handoff-note">{handoffStatus(handoff.status, language)}</p>}
              </section>
            ) : null}
            <div className="suggestions">{text.suggestions.map((suggestion) => <button key={suggestion} type="button" onClick={() => setQuestion(suggestion)}>{suggestion}</button>)}</div>
            <form className="chat-form" onSubmit={submitQuestion}><input value={question} onChange={(event) => setQuestion(event.target.value)} placeholder={text.questionPlaceholder} maxLength={500} disabled={isSending} /><button className="button button--primary" disabled={isSending || !question.trim()}>{text.send}</button></form>
          </section>
        </section>
      </section>
    </main>
  );
}

function MerchantPortal({
  profile,
  language,
  onLanguage,
  onSwitchAccount,
}: {
  profile: Profile;
  language: Language;
  onLanguage: (language: Language) => void;
  onSwitchAccount: () => void;
}) {
  const text = copy[language];
  const [view, setView] = useState<MerchantView>("overview");
  const [orders, setOrders] = useState<MerchantOrderOverview | null>(null);
  const [products, setProducts] = useState<MerchantProduct[]>([]);
  const [productDraft, setProductDraft] = useState<ProductDraft>({ name: "", description: "", price: "", stock: "" });
  const [isPublishingProduct, setIsPublishingProduct] = useState(false);
  const [productNotice, setProductNotice] = useState("");
  const [tickets, setTickets] = useState<HandoffTicket[]>([]);
  const [selected, setSelected] = useState<HandoffTicket | null>(null);
  const selectedTicketId = useRef<string | null>(null);
  const [thread, setThread] = useState<HandoffMessage[]>([]);
  const [reply, setReply] = useState("");
  const [resolutionNote, setResolutionNote] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [handoffSocketConnected, setHandoffSocketConnected] = useState(false);
  const [handoffSocketRetry, setHandoffSocketRetry] = useState(0);
  const [handoffTransport, setHandoffTransport] = useState<"live" | "reconnecting" | "fallback">("reconnecting");
  const [handoffUpdatedAt, setHandoffUpdatedAt] = useState("");
  const [activeAction, setActiveAction] = useState<MerchantAction>(null);

  const queued = tickets.filter((ticket) => ticket.status === "queued");
  const working = tickets.filter((ticket) => ticket.status === "claimed" && ticket.assigned_agent === profile.name);
  const archived = tickets.filter((ticket) => ["completed", "cancelled", "expired"].includes(ticket.status));
  const sentUnits = useMemo(() => orders?.shipped_items.reduce((total, item) => total + item.quantity, 0) ?? 0, [orders]);
  const pendingUnits = useMemo(() => orders?.pending_items.reduce((total, item) => total + item.quantity, 0) ?? 0, [orders]);

  useEffect(() => {
    selectedTicketId.current = selected?.ticket_id ?? null;
  }, [selected?.ticket_id]);

  async function loadData() {
    try {
      const currentTicketId = selectedTicketId.current;
      const [nextOrders, nextTickets, nextProducts] = await Promise.all([
        getMerchantOrders(),
        getMerchantHandoffs(),
        getMerchantProducts(),
      ]);
      setOrders(nextOrders);
      setTickets(nextTickets);
      setProducts(nextProducts);
      setHandoffUpdatedAt(new Date().toISOString());
      setError("");
      const refreshedSelected = currentTicketId ? nextTickets.find((ticket) => ticket.ticket_id === currentTicketId) ?? null : null;
      setSelected(refreshedSelected);
      if (refreshedSelected) {
        try {
          setThread(await getMerchantHandoffMessages(refreshedSelected.ticket_id));
        } catch (reason) {
          setError(reason instanceof Error ? reason.message : text.unable);
        }
      } else if (currentTicketId) {
        setThread([]);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : text.unable);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void loadData(); }, []);
  useEffect(() => {
    if (handoffSocketConnected) return;
    const timer = window.setInterval(() => { void loadData(); }, 15000);
    return () => window.clearInterval(timer);
  }, [handoffSocketConnected]);
  useEffect(() => {
    let retryTimer: number | undefined;
    let disposed = false;
    setHandoffTransport("reconnecting");
    const socket = new WebSocket(getMerchantHandoffSocketUrl());
    socket.onopen = () => {
      setHandoffSocketConnected(true);
      setHandoffTransport("live");
    };
    socket.onmessage = () => { void loadData(); };
    socket.onclose = () => {
      setHandoffSocketConnected(false);
      setHandoffTransport("fallback");
      if (!disposed) retryTimer = window.setTimeout(() => setHandoffSocketRetry((value) => value + 1), 5000);
    };
    socket.onerror = () => {
      setHandoffSocketConnected(false);
      setHandoffTransport("fallback");
    };
    return () => {
      disposed = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      socket.close();
    };
  }, [handoffSocketRetry]);

  async function openTicket(ticket: HandoffTicket) {
    setSelected(ticket);
    try { setThread(await getMerchantHandoffMessages(ticket.ticket_id)); } catch (reason) { setError(reason instanceof Error ? reason.message : text.unable); }
  }

  async function claim(ticket: HandoffTicket) {
    if (activeAction) return;
    setActiveAction("claim");
    setError("");
    try {
      const claimed = await claimMerchantHandoff(ticket.ticket_id, profile.name);
      await loadData();
      await openTicket(claimed);
    } catch (reason) { setError(reason instanceof Error ? reason.message : text.unable); } finally { setActiveAction(null); }
  }

  async function sendReply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || !reply.trim() || activeAction) return;
    setActiveAction("reply");
    setError("");
    try {
      await sendMerchantHandoffMessage(selected.ticket_id, profile.name, reply.trim());
      setReply("");
      setThread(await getMerchantHandoffMessages(selected.ticket_id));
    } catch (reason) { setError(reason instanceof Error ? reason.message : text.unable); } finally { setActiveAction(null); }
  }

  async function complete() {
    if (!selected || activeAction) return;
    setActiveAction("complete");
    setError("");
    try {
      await completeMerchantHandoff(selected.ticket_id, profile.name, resolutionNote.trim());
      setResolutionNote("");
      setThread(await getMerchantHandoffMessages(selected.ticket_id));
      await loadData();
    } catch (reason) { setError(reason instanceof Error ? reason.message : text.unable); } finally { setActiveAction(null); }
  }

  async function release() {
    if (!selected || activeAction) return;
    setActiveAction("release");
    setError("");
    try {
      const released = await releaseMerchantHandoff(selected.ticket_id);
      setSelected(released);
      setThread(await getMerchantHandoffMessages(released.ticket_id));
      await loadData();
    } catch (reason) { setError(reason instanceof Error ? reason.message : text.unable); } finally { setActiveAction(null); }
  }

  async function publishProduct(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isPublishingProduct) return;
    const name = productDraft.name.trim();
    const description = productDraft.description.trim();
    const price = Number(productDraft.price);
    const stockQuantity = Number(productDraft.stock);
    const priceCents = Math.round(price * 100);
    if (
      !name
      || !Number.isFinite(price)
      || price <= 0
      || Math.abs(price * 100 - priceCents) > 0.000001
      || !Number.isInteger(stockQuantity)
      || stockQuantity < 0
    ) {
      setError(text.invalidProductInput);
      return;
    }
    setIsPublishingProduct(true);
    setError("");
    setProductNotice("");
    try {
      const product = await createMerchantProduct({ name, description, price_cents: priceCents, stock_quantity: stockQuantity });
      setProducts((current) => [product, ...current]);
      setProductDraft({ name: "", description: "", price: "", stock: "" });
      setProductNotice(text.productPublished);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : text.unable);
    } finally {
      setIsPublishingProduct(false);
    }
  }

  const navigation: { key: MerchantView; label: string; count?: number; icon: string }[] = [
    { key: "overview", label: text.dashboard, icon: "◫" },
    { key: "products", label: text.productManagement, count: products.length, icon: "◇" },
    { key: "handoffs", label: text.handoffs, count: queued.length + working.length, icon: "◌" },
    { key: "archive", label: text.archive, count: archived.length, icon: "□" },
    { key: "settings", label: text.settings, icon: "⚙" },
  ];

  return (
    <main className="merchant-shell" dir={language === "ar" ? "rtl" : "ltr"}>
      <aside className="merchant-nav">
        <div className="brand"><span className="brand-mark">M</span>{text.brand}</div>
        <p className="nav-caption">{text.merchantHome}</p>
        <nav>{navigation.map((item) => <button className={view === item.key ? "is-active" : ""} type="button" onClick={() => { setView(item.key); setSelected(null); setThread([]); }} key={item.key}><span>{item.icon}</span>{item.label}{item.count ? <b>{item.count}</b> : null}</button>)}</nav>
        <div className="merchant-profile"><span className="avatar">{profile.name.slice(0, 1).toUpperCase()}</span><div><strong>{profile.name}</strong><small>{text.roleMerchant}</small></div><button type="button" aria-label={text.switchAccount} onClick={onSwitchAccount}>↪</button></div>
      </aside>
      <section className="merchant-workspace">
        <header className="workspace-header"><div><p className="section-kicker">{view === "overview" ? "OPERATIONS" : view === "products" ? "CATALOG" : "CUSTOMER CARE"}</p><h1>{navigation.find((item) => item.key === view)?.label}</h1></div><div className="header-actions">{view === "handoffs" ? <div className={`connection-status connection-status--${handoffTransport}`} role="status"><span className="connection-status__dot" /><div><strong>{realtimeStatus(handoffTransport, language)}</strong>{handoffUpdatedAt ? <small>{lastUpdatedLabel(handoffUpdatedAt, language)}</small> : null}</div></div> : null}<button className="button button--ghost" onClick={() => void loadData()}>{text.refresh}</button></div></header>
        {error ? <p className="form-error" role="alert">{error}</p> : null}
        {loading ? <div className="loading-panel">{text.loading}</div> : null}
        {!loading && view === "overview" ? <MerchantOverview orders={orders} sentUnits={sentUnits} pendingUnits={pendingUnits} language={language} /> : null}
        {!loading && view === "products" ? <MerchantProductsPage text={text} language={language} products={products} draft={productDraft} isPublishing={isPublishingProduct} notice={productNotice} onDraftChange={(change) => setProductDraft((current) => ({ ...current, ...change }))} onPublish={publishProduct} /> : null}
        {!loading && view === "handoffs" ? <HandoffWorkspace text={text} language={language} tickets={queued.concat(working)} selected={selected} thread={thread} agentName={profile.name} onOpen={openTicket} onClaim={claim} onReply={sendReply} onReplyChange={setReply} reply={reply} resolutionNote={resolutionNote} onResolutionNoteChange={setResolutionNote} onComplete={complete} onRelease={release} activeAction={activeAction} /> : null}
        {!loading && view === "archive" ? <HandoffWorkspace text={text} language={language} tickets={archived} selected={selected} thread={thread} agentName={profile.name} onOpen={openTicket} onClaim={claim} onReply={sendReply} onReplyChange={setReply} reply={reply} resolutionNote={resolutionNote} onResolutionNoteChange={setResolutionNote} onComplete={complete} onRelease={release} activeAction={activeAction} archive /> : null}
        {!loading && view === "settings" ? <div className="settings-page"><LanguageSettings language={language} onLanguage={onLanguage} onSwitchAccount={onSwitchAccount} /></div> : null}
      </section>
    </main>
  );
}

function AdminPortal({
  profile,
  language,
  onLanguage,
  onSwitchAccount,
}: {
  profile: Profile;
  language: Language;
  onLanguage: (language: Language) => void;
  onSwitchAccount: () => void;
}) {
  const text = copy[language];
  const [view, setView] = useState<AdminView>("merchants");
  const [pendingMerchants, setPendingMerchants] = useState<PendingMerchant[]>([]);
  const [accounts, setAccounts] = useState<AdminAccount[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  async function loadData() {
    try {
      const [nextMerchants, nextAccounts, nextAuditEvents] = await Promise.all([getPendingMerchants(), getAdminAccounts(), getAuditEvents()]);
      setPendingMerchants(nextMerchants);
      setAccounts(nextAccounts);
      setAuditEvents(nextAuditEvents);
      setError("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : text.unable);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void loadData(); }, []);

  async function approvePendingMerchant(username: string) {
    try {
      await approveMerchant(username);
      await loadData();
    } catch (reason) { setError(reason instanceof Error ? reason.message : text.unable); }
  }

  async function changeAccountStatus(username: string, accountStatus: "active" | "disabled") {
    try {
      await updateAccountStatus(username, accountStatus);
      await loadData();
    } catch (reason) { setError(reason instanceof Error ? reason.message : text.unable); }
  }

  const navigation: { key: AdminView; label: string; count?: number; icon: string }[] = [
    { key: "audit", label: text.auditLog, count: auditEvents.length, icon: "A" },
    { key: "merchants", label: text.merchantReview, count: pendingMerchants.length, icon: "✓" },
    { key: "accounts", label: text.accountManagement, icon: "◫" },
    { key: "settings", label: text.settings, icon: "⚙" },
  ];

  return <main className="merchant-shell" dir={language === "ar" ? "rtl" : "ltr"}>
    <aside className="merchant-nav">
      <div className="brand"><span className="brand-mark">M</span>{text.brand}</div>
      <p className="nav-caption">{roleLabel("admin", language)}</p>
      <nav>{navigation.map((item) => <button className={view === item.key ? "is-active" : ""} type="button" onClick={() => setView(item.key)} key={item.key}><span>{item.icon}</span>{item.label}{item.count ? <b>{item.count}</b> : null}</button>)}</nav>
      <div className="merchant-profile"><span className="avatar">{profile.name.slice(0, 1).toUpperCase()}</span><div><strong>{profile.name}</strong><small>{roleLabel("admin", language)}</small></div><button type="button" aria-label={text.switchAccount} onClick={onSwitchAccount}>↪</button></div>
    </aside>
    <section className="merchant-workspace">
      <header className="workspace-header"><div><p className="section-kicker">ACCESS CONTROL</p><h1>{navigation.find((item) => item.key === view)?.label}</h1></div><div className="header-actions"><button className="button button--ghost" onClick={() => void loadData()}>{text.refresh}</button></div></header>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      {loading ? <div className="loading-panel">{text.loading}</div> : null}
      {!loading && view === "merchants" ? <MerchantApprovalList text={text} merchants={pendingMerchants} onApprove={approvePendingMerchant} /> : null}
      {!loading && view === "accounts" ? <AccountManagementList text={text} accounts={accounts} onStatusChange={changeAccountStatus} /> : null}
      {!loading && view === "audit" ? <AuditEventList text={text} events={auditEvents} language={language} /> : null}
      {!loading && view === "settings" ? <div className="settings-page"><LanguageSettings language={language} onLanguage={onLanguage} onSwitchAccount={onSwitchAccount} /></div> : null}
    </section>
  </main>;
}

function MerchantOverview({ orders, sentUnits, pendingUnits, language }: { orders: MerchantOrderOverview | null; sentUnits: number; pendingUnits: number; language: Language }) {
  const text = copy[language];
  return <div className="overview-page">
    <div className="metric-grid"><article><span>↗</span><small>{text.shippedQuantity}</small><strong>{sentUnits}</strong><p>{orders?.shipped_items.length ?? 0} {text.shippedGoods}</p></article><article className="metric-card--amber"><span>◴</span><small>{text.pendingQuantity}</small><strong>{pendingUnits}</strong><p>{orders?.pending_items.length ?? 0} {text.unshippedGoods}</p></article></div>
    <div className="fulfillment-grid"><FulfillmentTable title={text.shippedGoods} items={orders?.shipped_items ?? []} empty={text.noShipped} language={language} /><FulfillmentTable title={text.unshippedGoods} items={orders?.pending_items ?? []} empty={text.noPending} language={language} pending /></div>
  </div>;
}

function MerchantProductsPage({
  text, language, products, draft, isPublishing, notice, onDraftChange, onPublish,
}: {
  text: Text; language: Language; products: MerchantProduct[]; draft: ProductDraft; isPublishing: boolean; notice: string;
  onDraftChange: (change: Partial<ProductDraft>) => void; onPublish: (event: FormEvent<HTMLFormElement>) => void;
}) {
  return <div className="product-management-page">
    <section className="product-publish-card">
      <div><p className="section-kicker">CATALOG</p><h2>{text.newProduct}</h2><p>{text.productManagementHint}</p></div>
      <form onSubmit={onPublish}>
        <label>{text.listingName}<input value={draft.name} onChange={(event) => onDraftChange({ name: event.target.value })} placeholder={text.listingNamePlaceholder} maxLength={160} disabled={isPublishing} required /></label>
        <label>{text.listingDescription}<textarea value={draft.description} onChange={(event) => onDraftChange({ description: event.target.value })} placeholder={text.listingDescriptionPlaceholder} maxLength={2000} rows={4} disabled={isPublishing} /></label>
        <div className="product-form-grid">
          <label>{text.price}<input type="number" inputMode="decimal" value={draft.price} onChange={(event) => onDraftChange({ price: event.target.value })} min="0.01" max="1000000" step="0.01" disabled={isPublishing} required /></label>
          <label>{text.stock}<input type="number" inputMode="numeric" value={draft.stock} onChange={(event) => onDraftChange({ stock: event.target.value })} min="0" max="1000000" step="1" disabled={isPublishing} required /></label>
        </div>
        <button className="button button--primary" disabled={isPublishing}>{isPublishing ? text.loading : text.publishProduct}</button>
      </form>
      {notice ? <p className="form-notice" role="status">{notice}</p> : null}
    </section>
    <section className="product-list-card">
      <div className="product-list-card__head"><div><p className="section-kicker">CATALOG</p><h2>{text.activeListings}</h2></div><b>{products.length}</b></div>
      {products.length ? <div className="product-grid">{products.map((product) => <article key={product.product_id}>
        <div className="product-card__top"><span className="icon-tile">◇</span><span className="status-pill status-pill--claimed">{product.status === "active" ? text.activeListing : product.status}</span></div>
        <h3>{product.name}</h3>
        {product.description ? <p>{product.description}</p> : null}
        <div className="product-card__meta"><strong>{formatProductPrice(product.price_cents, language)}</strong><span>{text.stock} {product.stock_quantity}</span></div>
      </article>)}</div> : <p className="empty-state">{text.noProducts}</p>}
    </section>
  </div>;
}

function FulfillmentTable({ title, items, empty, language, pending = false }: { title: string; items: MerchantOrderOverview["shipped_items"]; empty: string; language: Language; pending?: boolean }) {
  const text = copy[language];
  return <section className={`fulfillment-table ${pending ? "fulfillment-table--pending" : ""}`}><div className="table-title"><span className="icon-tile">{pending ? "◴" : "↗"}</span><h2>{title}</h2></div>{items.length ? <table><thead><tr><th>{text.product}</th><th>{text.order}</th><th>{text.quantity}</th><th>{text.status}</th></tr></thead><tbody>{items.map((item) => <tr key={`${item.order_number}-${item.product_name}`}><td>{productName(item.product_name, language)}</td><td><code>{item.order_number}</code></td><td><b>{item.quantity}</b></td><td><span className={`status-pill status-pill--${pending ? "queued" : "claimed"}`}>{orderStatus(item.status, language)}</span></td></tr>)}</tbody></table> : <p className="empty-state">{empty}</p>}</section>;
}

function MerchantApprovalList({ text, merchants, onApprove }: { text: Text; merchants: PendingMerchant[]; onApprove: (username: string) => void }) {
  return <section className="approval-list"><div className="approval-list__head"><div><p className="section-kicker">ACCESS CONTROL</p><h2>{text.pendingMerchants}</h2></div><b>{merchants.length}</b></div>{merchants.length ? merchants.map((merchant) => <article key={merchant.username}><span className="avatar">{merchant.username.slice(0, 1).toUpperCase()}</span><div><strong>{merchant.username}</strong><small>{text.roleMerchant}</small></div><button className="button button--primary" type="button" onClick={() => void onApprove(merchant.username)}>{text.approveMerchant}</button></article>) : <p className="empty-state">{text.noPendingMerchants}</p>}</section>;
}

function AccountManagementList({ text, accounts, onStatusChange }: { text: Text; accounts: AdminAccount[]; onStatusChange: (username: string, status: "active" | "disabled") => void }) {
  return <section className="approval-list account-management-list"><div className="approval-list__head"><div><p className="section-kicker">ACCESS CONTROL</p><h2>{text.accountManagement}</h2></div><b>{accounts.length}</b></div>{accounts.length ? accounts.map((account) => <article key={account.username}><span className="avatar">{account.username.slice(0, 1).toUpperCase()}</span><div><strong>{account.username}</strong><small>{account.role === "merchant" ? text.roleMerchant : text.roleCustomer} · {account.account_status === "disabled" ? text.accountDisabled : account.account_status === "active" ? text.accountActive : text.pendingClaim}</small></div><span className={`status-pill status-pill--${account.account_status === "disabled" ? "completed" : account.account_status === "pending" ? "queued" : "claimed"}`}>{account.account_status === "disabled" ? text.accountDisabled : account.account_status === "active" ? text.accountActive : text.pendingClaim}</span>{account.account_status !== "pending" ? <button className="button button--ghost" type="button" onClick={() => void onStatusChange(account.username, account.account_status === "disabled" ? "active" : "disabled")}>{account.account_status === "disabled" ? text.enableAccount : text.disableAccount}</button> : null}</article>) : <p className="empty-state">—</p>}</section>;
}

function AuditEventList({ text, events, language }: { text: Text; events: AuditEvent[]; language: Language }) {
  return <section className="approval-list audit-event-list"><div className="approval-list__head"><div><p className="section-kicker">ACCOUNTABILITY</p><h2>{text.auditLog}</h2></div><b>{events.length}</b></div>{events.length ? events.map((event) => <article key={`${event.created_at}-${event.event_type}-${event.subject}`}><span className="avatar">{event.event_type.slice(0, 1).toUpperCase()}</span><div><strong>{event.event_type}</strong><small>{event.actor_username} · {event.subject}{event.detail ? ` · ${event.detail}` : ""}</small></div><small>{formatTimestamp(event.created_at, language)}</small></article>) : <p className="empty-state">—</p>}</section>;
}

function HandoffWorkspace({
  text, language, tickets, selected, thread, agentName, onOpen, onClaim, onReply, onReplyChange, reply, resolutionNote, onResolutionNoteChange, onComplete, onRelease, activeAction, archive = false,
}: {
  text: Text; language: Language; tickets: HandoffTicket[]; selected: HandoffTicket | null; thread: HandoffMessage[]; agentName: string;
  onOpen: (ticket: HandoffTicket) => void; onClaim: (ticket: HandoffTicket) => void; onReply: (event: FormEvent<HTMLFormElement>) => void;
  onReplyChange: (reply: string) => void; reply: string; resolutionNote: string; onResolutionNoteChange: (note: string) => void; onComplete: () => void; onRelease: () => void; activeAction: MerchantAction; archive?: boolean;
}) {
  const empty = archive ? text.noArchive : text.noQueue;
  return (
    <div className="handoff-workspace">
      <section className="ticket-list">
        <div className="ticket-list-head"><div><h2>{archive ? text.completedRecords : text.pendingClaim}</h2><p>{archive ? text.transcript : text.queueDescription}</p></div><b>{tickets.length}</b></div>
        {tickets.length ? tickets.map((ticket) => (
          <article className={selected?.ticket_id === ticket.ticket_id ? "ticket-row is-active" : "ticket-row"} key={ticket.ticket_id}>
            <button className="ticket-row__open" type="button" onClick={() => void onOpen(ticket)} aria-pressed={selected?.ticket_id === ticket.ticket_id}>
              <span className={`ticket-dot ticket-dot--${ticket.status}`} />
              <div><strong>{ticket.ticket_id}</strong><p>{ticket.summary}</p><small>{handoffStatus(ticket.status, language)} · {ticket.order_number} · {slaLabel(language)} {formatTimestamp(ticket.sla_due_at, language)}</small></div>
              <span className={`priority-tag priority-tag--${ticket.priority}`}>{handoffPriorityLabel(ticket.priority, language)}</span>
            </button>
            {ticket.status === "queued" && !archive ? <button className="claim-mini" type="button" onClick={() => void onClaim(ticket)} disabled={activeAction !== null} aria-label={`${text.claim} ${ticket.ticket_id}`}>{activeAction === "claim" ? text.loading : text.claim}</button> : null}
          </article>
        )) : <p className="empty-state">{empty}</p>}
      </section>
      <section className="ticket-detail">
        {selected ? <>
          <div className="detail-head"><div><p className="section-kicker">{text.selectedTicket} · {selected.order_number} · {handoffPriorityLabel(selected.priority, language)} · {slaLabel(language)} {formatTimestamp(selected.sla_due_at, language)}</p><h2>{selected.ticket_id}</h2></div><span className={`status-pill status-pill--${selected.status}`}>{handoffStatus(selected.status, language)}</span></div>
          <div className="merchant-thread">{thread.length ? thread.map((message) => <div className={`human-message human-message--${message.sender_role}`} key={message.message_id}><span>{message.sender_role === "merchant" ? agentName : message.sender_role === "assistant" ? text.ai : text.customer} · {formatTimestamp(message.created_at, language)}</span><p>{message.content}</p></div>) : <p className="empty-state">{text.loading}</p>}</div>
          {selected.status === "queued" ? <button className="button button--primary" onClick={() => void onClaim(selected)} disabled={activeAction !== null}>{activeAction === "claim" ? text.loading : text.claim}</button> : selected.status === "claimed" && selected.assigned_agent === agentName ? <>
            <form className="chat-form" onSubmit={onReply}><input value={reply} onChange={(event) => onReplyChange(event.target.value)} placeholder={text.replyPlaceholder} maxLength={500} disabled={activeAction !== null} /><button className="button button--primary" disabled={!reply.trim() || activeAction !== null}>{activeAction === "reply" ? text.loading : text.reply}</button></form>
            <input className="resolution-input" value={resolutionNote} onChange={(event) => onResolutionNoteChange(event.target.value)} placeholder={text.resolutionNote} maxLength={500} disabled={activeAction !== null} />
            <div className="ticket-actions"><button className="button button--ghost" type="button" onClick={onRelease} disabled={activeAction !== null}>{activeAction === "release" ? text.loading : text.releaseHandoff}</button><button className="button button--complete" type="button" onClick={onComplete} disabled={activeAction !== null}>{activeAction === "complete" ? text.loading : text.complete}</button></div>
          </> : <p className="handoff-note">{selected.status === "completed" ? `${text.completedHuman}${selected.resolution_note ? ` ${text.resolutionNote}: ${selected.resolution_note}` : ""}` : handoffStatus(selected.status, language)}</p>}
        </> : <div className="empty-detail"><span>○</span><p>{text.selectTicket}</p></div>}
      </section>
    </div>
  );
}

export default function App() {
  const [language, setLanguage] = useState<Language>(() => {
    const savedLanguage = globalThis.localStorage?.getItem("customer-service-language");
    return savedLanguage === "en" || savedLanguage === "ar" || savedLanguage === "zh" ? savedLanguage : "zh";
  });
  const [profile, setProfile] = useState<Profile | null>(null);
  const [isRestoringSession, setIsRestoringSession] = useState(true);

  useEffect(() => {
    globalThis.localStorage?.setItem("customer-service-language", language);
  }, [language]);

  useEffect(() => {
    const restoreSession = async () => {
      try {
        const account = await getAccountSession();
        if (account) {
          setProfile({ role: account.role, name: account.username });
          return;
        }
      } catch {
        // The login screen remains usable when the API is temporarily unavailable.
      } finally {
        setIsRestoringSession(false);
      }
    };
    void restoreSession();
  }, []);

  async function login(nextProfile: Profile, password: string, mfaCode?: string) {
    try {
      const account = await loginAccount(nextProfile.role, nextProfile.name, password, mfaCode);
      setProfile({ role: account.role, name: account.username });
    } catch (error) { throw error; }
  }

  async function register(nextProfile: { role: RegisterableAccountRole; name: string }, password: string) {
    const account = await registerAccount(nextProfile.role, nextProfile.name, password);
    if (!account.authenticated) return "pending";
    setProfile({ role: account.role, name: account.username });
  }

  async function switchAccount() {
    try { await logoutAccount(); } catch { /* local state still safely returns to role selection */ }
    setProfile(null);
  }

  if (isRestoringSession) return <main className="session-loading" dir={language === "ar" ? "rtl" : "ltr"}>{copy[language].loading}</main>;
  if (!profile) return <LoginScreen language={language} onLanguage={setLanguage} onLogin={login} onRegister={register} />;
  if (profile.role === "customer") return <CustomerPortal profile={profile} language={language} onLanguage={setLanguage} onSwitchAccount={() => void switchAccount()} />;
  if (profile.role === "admin") return <AdminPortal profile={profile} language={language} onLanguage={setLanguage} onSwitchAccount={() => void switchAccount()} />;
  return <MerchantPortal profile={profile} language={language} onLanguage={setLanguage} onSwitchAccount={() => void switchAccount()} />;
}

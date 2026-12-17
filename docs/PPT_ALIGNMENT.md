# 答辩 PPT 对照与本次可演示优化

本文件将“跨境智能客服系统-课程答辩-润色版-修改前备份.pptx”中的目标能力，与仓库中可以实际运行、测试和演示的实现分开记录，避免答辩时把规划能力表述为已经接入的生产能力。

## 本次完成的闭环

| PPT 目标 | 现有实现 | 本次补强 | 如何演示 |
| --- | --- | --- | --- |
| 订单、物流等强确定性工具优先 | `orders.json` 本地订单与规则查单 | 新增独立 `logistics_lookup` 工具；有订单号时直接查物流，无订单号时在同一会话收集订单号 | 在网页输入“查 ORD-100001 的物流”，应显示 DHL、运单号和“本次处理：物流查询” |
| 人工客服接管队列 | 原先只提示转人工 | 转人工生成 `HND-000001` 格式的服务单；管理员可读取、原子领取 | 未命中问题会返回服务单号；登录后请求 `GET /api/admin/handoffs`，再调用领取接口 |
| 隐私与安全保护 | 已有敏感信息、退款和提示词注入转人工 | 手机号也纳入敏感输入；队列只保存经脱敏的摘要，不保存原订单号、手机号、密钥 | 输入“我的手机号是 13800138000，订单 ORD-100001…”；队列中应显示 `[REDACTED_PHONE]` 与 `[REDACTED_ORDER]` |
| 用户过程反馈、工具轨迹 | 已显示耗时与知识来源 | 聊天等待时显示“正在识别/查询物流/创建投诉单”；回答后显示工具轨迹 | 发送任意问题，响应到达前可看到处理提示；查物流、知识库、转人工分别显示对应轨迹 |

## 数据流

```text
网页问题 + 浏览器会话 ID
  -> FastAPI /api/chat
  -> Agent 规则：安全 > 投诉 > 活跃状态机 > 物流/订单 > FAQ/RAG
  -> 物流：data/orders.json 的状态、承运商、运单号、建议
  -> 转人工：脱敏摘要 -> 内存仓储（配置 DATABASE_URL 后为 PostgreSQL）
  -> 返回 answer、category、tool_calls、sources、performance
  -> React 显示回答、过程状态、工具轨迹、知识来源
```

退换货会话状态默认保存在内存；设置 `REDIS_URL` 后会使用 Redis TTL。人工队列默认保存在内存，进程重启会清空；设置 `DATABASE_URL` 后会写入 PostgreSQL 的 `after_sales_cases` 表。两种模式都不会存储真实支付卡、证件或原始密钥。

## 商家人工服务接口（用于答辩演示）

人工服务接口需先通过 `POST /api/auth/login` 以 `role: "merchant"` 登录；知识库重载需以 `role: "admin"` 登录（生产环境还需 TOTP）。两者都使用 `HttpOnly` Cookie；不要把密码写在前端或命令历史中。

| 接口 | 用途 |
| --- | --- |
| `GET /api/admin/handoffs` | 查看等待或已领取的人工服务单 |
| `POST /api/admin/handoffs/{ticket_id}/claim` | 用 `{"agent_name":"demo-agent"}` 领取一个等待工单；重复领取返回 `409` |
| `POST /api/admin/knowledge/reload` | 在管理员会话下显式重载知识库；普通检索最多约一秒检测一次文件变更 |

## 尚未宣称完成的 PPT 目标

- 未对接真实电商、物流或支付平台；订单和物流均是 `data/orders.json` 的本地模拟数据。
- 未提供 React 管理后台、用户注册/JWT、图片上传/OCR、真正的坐席实时对话页或“我的订单”身份校验页；目前提供的是受保护的管理 API。
- Kimi 可在显式启用后仅做意图分类；公开未知问题不会由模型补全事实。本地没有已部署、已评测的 Qwen LoRA 权重。
- RAG 当前是 BM25 + 无 GPU 的确定性本地向量 + RRF，不是 Chroma/bge-m3/Cross-Encoder 的线上配置。
- `docker-compose.yml` 是单机开发编排。生产高可用还需多副本 API、共享 PostgreSQL/Redis、负载均衡、备份、告警和故障演练。

## 验收命令

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
.\.venv\Scripts\python.exe -m backend.scripts.evaluate_golden_qa
npm --prefix frontend run test -- --run
npm --prefix frontend run build
```

通过后，浏览器打开 `http://127.0.0.1:5173/`。如后端已经在本次改动前启动，请先停止后端再按 README 的“启动后端”命令重启，然后刷新页面；开发服务器会自动加载前端源码变更。

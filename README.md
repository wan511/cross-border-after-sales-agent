# 跨境电商售后 Agent 系统

这是可本地演示、可评测、可容器化的中/英/阿跨境售后 Agent。它把“问候/FAQ/知识咨询—查单/查物流—投诉—退换货—人工接管”放入一条受控链路：高确定性和高风险流程始终走规则与状态机；知识库未命中时明确拒答并推荐人工客服，公开聊天链路不会让模型补全或猜测事实。

本地无需 GPU、Redis、PostgreSQL 或模型密钥即可运行：Hybrid RAG 使用 BM25 + 本地向量 + RRF，订单使用 JSON 演示数据，售后状态和记录使用内存实现。配置 Redis、PostgreSQL、端侧 Qwen 服务和 Kimi 密钥后，部署环境会自动切换到对应适配器。完整边界见 [架构说明](docs/ARCHITECTURE.md)。

## 当前目录结构

```text
.
├── backend/                 # Python / FastAPI 后端
│   ├── app/main.py           # REST、WebSocket、热更新与指标接口
│   ├── app/agent.py          # 规则短路、工具约束与退换货状态机
│   ├── app/knowledge.py      # BM25 + 向量 + RRF 混合检索与热更新
│   ├── app/model_router.py   # Qwen / Kimi 分层模型路由
│   ├── app/intent_classifier.py # 可选的 Kimi 意图分类与结果校验
│   ├── tests/test_chat.py    # 知识库聊天接口测试
│   └── requirements.txt      # 后端依赖
├── frontend/                # React / TypeScript 前端
│   ├── src/App.tsx           # 网页聊天与来源引用显示
│   ├── src/api.ts            # 调用统一聊天接口的代码
├── data/knowledge/           # 中/英/阿可编辑知识库副本
├── data/orders.json           # 本地模拟订单数据
│   └── src/config.test.ts    # 前端单元测试
├── docs/                    # 架构、评测、安全与部署说明
└── README.md
```

## 需要安装什么

你需要在 Windows 上安装：

- **Node.js 20 或更高版本**（会自带 npm）：用于运行 React 前端。
- **Python 3.12 或兼容版本**：用于运行 FastAPI 后端。
- 一个浏览器，例如 Chrome、Edge 或 Firefox。

本机已检测到 Node.js 20.19.0、npm 10.8.2 和 Python 3.12.7，因此可以直接继续。

## 第一次安装依赖

请在项目根目录 `D:\download\shixi\zhinengkefu` 打开 PowerShell，并依次运行：

```powershell
# 1. 创建并启用 Python 虚拟环境（只需创建一次）
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 如果上一行被 PowerShell 的执行策略阻止，请仅为当前窗口运行：
# Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
# 然后再次执行 .\.venv\Scripts\Activate.ps1

# 2. 安装后端依赖
python -m pip install --upgrade pip
python -m pip install -r backend\requirements.txt

# 3. 安装前端依赖
npm --prefix frontend install
```

依赖安装完成后，项目根目录会出现 `.venv`，`frontend` 目录会出现 `node_modules` 和 `package-lock.json`。它们都是本机生成的依赖文件，不应手动编辑或提交密钥。

## 如何启动

需要打开 **两个 PowerShell 窗口**，都进入项目根目录。

### 窗口 1：启动后端

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

看到 `Uvicorn running on http://127.0.0.1:8000` 即表示后端已启动。保持这个窗口运行。

### 窗口 2：启动前端

```powershell
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173
```

看到 `Local: http://127.0.0.1:5173/` 即表示前端已启动。按 `Ctrl + C` 可以停止对应服务。

## 应该在浏览器打开什么地址

- 主页面：<http://127.0.0.1:5173/>
- 后端健康检查：<http://127.0.0.1:8000/api/health>
- 后端自动接口文档：<http://127.0.0.1:8000/docs>

当两个服务都启动后，先在登录页选择身份：

- **注册账号**：点击登录卡片中的“注册”，只能选择顾客或商家身份，填写账号和至少 12 位的密码。顾客注册后自动登录；商家注册会进入待审核状态。管理员不是商家账号，不能在注册页创建；密码仅以 scrypt 哈希保存。本地未配置 PostgreSQL 时账号随服务重启重置。
- **顾客端**：使用顾客账号登录后，可看到自己分别向不同商家购买的订单。普通聊天会优先检索同语言知识库并显示来源，订单和物流问题仍由受控工具处理；知识不足或安全风险场景只会给出安全提示，不会自动创建人工会话。顾客必须选择自己名下的订单后才能点击“转人工服务”；后端会同时核验“顾客—订单—商家”关系，工单只能发送到该订单所属商家。已完成工单保留为历史记录，不会阻止顾客创建下一次人工服务。
- **商家端**：商家工作台只展示自己的已发货/未发货商品及数量，也只会收到顾客明确转给自己的人工会话。队列按紧急程度和等待时间排序，显示每个会话的首响 SLA；认领后可回复顾客，点击“完成并归档”会保留完整会话记录。
- **管理员能力**：管理员是独立登录身份，只能审核商家注册申请、查看账号和停用或恢复账号；管理员不能查看商家订单、认领人工会话或代替商家回复。系统不会允许停用最后一个启用的管理员。被停用、退出或修改密码的账号会使服务端会话版本递增，已签发 Cookie 会立即失效；生产环境可通过 `ADMIN_MFA_SECRET` 启用管理员 TOTP 双重验证。

三个端的“设置”均可在中文、English、العربية之间切换界面语言，也可切换账号；语言偏好会保存在浏览器中，登录页刷新也会恢复有效会话。人工队列与会话使用 WebSocket 推送，网络中断时自动保留短轮询回退。开发/测试环境会创建以下演示账号，密码均为 `DemoPass!2026`：管理员 `admin_demo`，商家 `merchant_nova` 与 `merchant_luna`，顾客 `customer_chen` 与 `customer_liu`。两位顾客都分别拥有来自两家商家的不同数量商品；用普通窗口和无痕窗口分别登录顾客、目标商家即可完整演示人工接管。订单查询框输入自己名下的 `ORD-100001` 等订单号会返回状态、物流公司、运单号和物流建议。如果后端没有启动，页面会提示暂时无法连接客服服务。

## 如何运行测试

确保已经完成依赖安装。在项目根目录执行：

```powershell
# 后端：验证健康检查、固定 FAQ、知识库聊天和模拟订单查询接口
.\.venv\Scripts\Activate.ps1
python -m pytest backend\tests -q

# 前端：验证前端拼出的后端地址正确
npm --prefix frontend run test -- --run

# 可选：检查前端 TypeScript 编译和生产构建
npm --prefix frontend run build

# 聊天链路分段性能采样（固定 FAQ、知识库、订单、模糊咨询）
.\.venv\Scripts\python.exe -m backend.scripts.profile_chat
```

预期结果：后端与前端测试均显示 `passed`，构建命令显示 `built in ...`。若命令报错，请保留完整输出，先不要自行删除文件。

## 当前架构的数据如何流动

```text
浏览器输入问题并点击发送
  → frontend/src/App.tsx / api.ts 请求 REST 或 WebSocket
  → backend/app/main.py 识别中文、英文或阿拉伯语
  → backend/app/agent.py 先处理问候、订单/物流、投诉、资金/隐私风险与退换货状态机
  → 启用意图分类时，Kimi 仅判断其余自由输入属于哪个受限类别
  → 无法安全回答：明确拒答并提示顾客可自行点击“转人工服务”
  → knowledge.py 用 BM25 + 本地向量 + RRF 优先检索对应语言副本；未命中时才回退 FAQ
  → 只有顾客主动转人工：生成脱敏 HND 人工服务单，商家可领取
  → 不调用模型补全未知事实；业务工具也不会暴露给模型
  → 返回 { answer, category, language, sources, tool_calls, performance }
  → App.tsx 按阿拉伯语 RTL 或普通方向显示回答、过程状态、工具轨迹和来源
```

知识资料就是 `data/knowledge` 内的 UTF-8 Markdown/TXT 文件；新增或修改文件后，下一个请求会自动重建索引。当前本地向量是无 GPU 的确定性基线，不应宣传为训练好的跨语言 embedding；生产需先用 Golden QA 验证替换后的 embedding 服务。订单演示数据不包含真实买家信息。

## 如何测试订单查询

订单号格式必须为 `ORD-` 加 6 位数字。可以在页面输入：

- `ORD-100001`：正常订单，返回已发货和 DHL 物流建议。
- `ORD-999999`：格式正确但不存在，返回“未找到订单”。
- `100001`：格式错误，返回格式提示。

可直接编辑 `data/orders.json` 的演示记录；它不包含、也不应填入真实买家或真实订单信息。

## Agent 工具路由（当前更新）

可选的模型意图分类用于自由聊天中的非固定表达。先在服务端配置 `KIMI_API_KEY`，再设置 `INTENT_CLASSIFIER_ENABLED=true` 并重启后端；未启用时保留原有规则。分类器只返回 `order_lookup`、`logistics_lookup`、`return_request`、`complaint`、`knowledge_question` 或 `unknown` 及置信度，不生成回答，也不接收原始订单号。安全规则和正在进行的多轮流程优先；低置信度或不明确的问题继续检索知识库。模型识别出的投诉会先征求确认。分类服务故障时回退到原有规则，转人工仍须顾客主动点击。当前仅接入 Kimi 分类客户端，端侧 Qwen 仍用于原有预留适配器。

聊天接口会先执行确定性规则：输入订单号会查询订单；明确“查物流”会使用独立物流工具并在缺少订单号时收集订单号；明确退换货会依次收集订单号和原因；明确投诉会创建投诉单。普通问题会优先由 Hybrid RAG 检索同语言知识库并返回来源；退款、赔偿、手机号、银行卡号或证件信息等风险场景会安全拒答，提示顾客自行选择人工服务。只有顾客点击“转人工服务”时才会生成 `HND-` 服务单号，并将脱敏快照放入受商家登录保护的领取队列。系统不会用模型编造未知事实。答辩 PPT 的实现对照与未实现边界见 [docs/PPT_ALIGNMENT.md](docs/PPT_ALIGNMENT.md)。

公开聊天不会调用模型补全知识库未命中的事实；启用意图分类时，Kimi 只返回受限的类别与置信度。中文端侧 Qwen 与 Kimi K2.6 的回答适配器仍保留给后续“基于已检索证据的受控改写”能力，启用前必须补充引用一致性评测。完整的路由表、状态机和失败策略见 [docs/AGENT_TOOL_ROUTING.md](docs/AGENT_TOOL_ROUTING.md)。

## 可选意图分类的模型配置

项目使用 Kimi 的 Chat Completions 兼容接口，并将模型名默认设为 `kimi-k2.6`。模型和 API 格式可参阅 Kimi 官方的[模型列表](https://platform.kimi.ai/docs/models)和 [Chat Completions 文档](https://platform.kimi.com/docs/api/chat)。

```powershell
# 1. 只在自己的电脑或部署平台创建真实密钥文件；.env 已被 Git 忽略
Copy-Item .env.example .env

# 2. 编辑 .env，填入从 Kimi 平台创建的密钥。绝不能写进 VITE_*、前端代码或 Git。
KIMI_API_KEY=你的_Kimi_API_密钥
KIMI_MODEL=kimi-k2.6
INTENT_CLASSIFIER_ENABLED=true

# 可选：为后续“仅基于检索证据的改写”准备已部署的 Qwen3.5-2B + LoRA 兼容端点
EDGE_QWEN_BASE_URL=http://qwen-inference.example.internal/v1
EDGE_QWEN_MODEL=Qwen3.5-2B-LoRA
```

默认关闭意图分类，未设置 `INTENT_CLASSIFIER_ENABLED=true` 时公开聊天的模型调用次数仍为 `0`。启用后，分类器会收到脱敏后的问题文本，返回固定类别和置信度；原始订单号、业务工具、退款操作和密钥不会传给模型。分类器不会生成客服答案，未知问题仍会安全拒答，只有顾客主动点击转人工时才会创建人工会话。

## 上线安全与 Docker 启动

上线前先阅读 [docs/SECURITY_RELEASE_CHECKLIST.md](docs/SECURITY_RELEASE_CHECKLIST.md)。真实密钥只能保存在未提交的 `.env` 或部署平台的环境变量中；`.env.example` 用于本地开发，生产必须使用 `.env.production.example`。

```powershell
# 1. 创建生产配置文件（不要提交这个文件）
Copy-Item .env.production.example .env

# 2. 交互式生成管理员密码哈希；把输出复制到 .env 的 ADMIN_PASSWORD_HASH，
#    同时填写唯一的 INITIAL_ADMIN_USERNAME 和密码管理器生成的 ADMIN_MFA_SECRET
.\.venv\Scripts\python.exe -m backend.scripts.generate_admin_password_hash

# 3. 从密码管理器生成 API_AUTH_TOKEN、ADMIN_SESSION_SECRET、POSTGRES_PASSWORD（均使用真实值），
#    将 DATABASE_URL 中的数据库密码替换为同一值，设置真实 ALLOWED_ORIGINS，然后启动完整容器
docker compose up --build
```

容器会构建 API、PostgreSQL 与 Redis，并提供前端页面；浏览器打开 <http://127.0.0.1:8000/>。容器健康检查使用 <http://127.0.0.1:8000/api/health/ready>，Prometheus 可抓取 <http://127.0.0.1:8000/metrics>，实时客户端可连接 `ws://127.0.0.1:8000/ws/chat`。

生产模式下，容器在数据库迁移后会使用 `INITIAL_ADMIN_USERNAME` 与 `ADMIN_PASSWORD_HASH` **仅创建一次**首个管理员；已有账号绝不会被环境变量覆盖。管理员使用 `POST /api/auth/login` 并传入 `role: "admin"` 和 TOTP 验证码登录，成功后浏览器获得 `HttpOnly` 会话 Cookie；管理员会话只能访问审核和账号管理接口。兼容演示用的 `POST /api/orders/query` 必须携带服务端保存的 `X-API-Key`，不能把这个密钥编译进浏览器前端；顾客门户使用受顾客登录会话保护的 `/api/customer/orders` 和 `/api/customer/orders/query`。公开聊天接口和 WebSocket 都会校验可信来源、限流和输入格式；接入真实订单前还需要用户身份认证和订单归属校验。

## 如何维护知识库

将新的 UTF-8 `.md` 或 `.txt` 文件放入 `data/knowledge/zh`、`data/knowledge/en` 或 `data/knowledge/ar`；现有根目录文件作为中文兼容资料保留。建议使用一个一级标题表示文档标题、多个二级标题表示不同主题；每个二级标题会成为一个独立检索单元。索引会缓存，并在最多约 1 秒内检测到文件变化；受管理员登录保护的 `POST /api/admin/knowledge/reload` 可立即重建索引。文件无法读取或不是 UTF-8 时，聊天会安全拒答而不是猜测内容。

# 跨境售后 Agent 架构

## 当前安全链路

```text
REST / WebSocket 请求
  -> 语言识别（中 / 英 / 阿）
  -> 安全规则与已有的退换货/物流状态
  -> 可选的 Kimi 意图分类（仅返回类别，不提供业务工具）
  -> 订单、投诉、退换货等受控流程
  -> Hybrid RAG（BM25 + 本地向量 + RRF）
  -> 未命中时尝试固定 FAQ
  -> 命中：原文摘要 + 文件/章节引用
  -> 未命中：明确拒答 + 人工客服推荐
```

公开聊天链路不会调用大模型回答知识库未命中的问题，因此不会以生成文本捏造店铺政策、商品参数、订单或物流事实。

## 检索与知识热更新

- `backend/app/knowledge.py`：按中、英、阿语料过滤候选，使用 BM25、确定性本地向量和 RRF 排序。
- 知识文件使用 UTF-8 Markdown/TXT；一级标题为文档名、二级标题为可引用的检索块。
- 索引缓存资料、词频和本地向量；最多每秒检查一次文件签名并在变化后原子重建，管理员也可调用受保护的 `POST /api/admin/knowledge/reload` 立即重载。
- `backend/app/main.py` 只将命中块的原文摘要写入回答，并返回 `sources` 中的标题、章节和文件路径。

当前语料位于 `data/knowledge/zh`、`data/knowledge/en` 和 `data/knowledge/ar`。其中演示政策必须在生产前用真实、已审批的店铺资料替换。

## 售后状态和数据

- `backend/app/agent.py`：订单号查询、退换货三步状态机、投诉、资金/隐私保护和未知知识拒答。
- `backend/app/state.py`：未设置 `REDIS_URL` 时使用内存；设置后以 Redis TTL 保存会话状态。
- `backend/app/repository.py`：未设置 `DATABASE_URL` 时使用内存；设置后把投诉和售后单写入 PostgreSQL。
- `backend/app/metrics.py`：`GET /metrics` 暴露不包含问题正文、订单号或密钥的 Prometheus 指标，并使用路由模板避免工单 ID 造成高基数标签。

## 实时更新

- WebSocket 握手必须匹配 `ALLOWED_ORIGINS`，且连接和公开聊天消息均受限流保护。
- 人工服务在建立连接时发送一次快照；后续仅在工单创建、认领、消息、完成、释放、取消、评价或过期时推送更新。配置 Redis 时通过 Pub/Sub 跨 API 实例广播；浏览器仅在 Socket 断开时采用低频轮询回退。

## 模型适配器边界

设置 `INTENT_CLASSIFIER_ENABLED=true` 且配置 `KIMI_API_KEY` 后，Kimi 仅用于自由聊天的意图分类。分类输入遮蔽订单号等常见敏感值，输出必须通过类别白名单和置信度校验；推断的投诉还需顾客确认。默认关闭此功能；模型不可用时回退原有规则。分类结果本身不提供订单、退款、投诉、状态机或人工接管工具权限。Kimi 和端侧 Qwen 的回答适配器仍不处于知识库未命中的公开回答路径；未来受控改写或翻译需先通过引用一致性评测。

## 部署边界

`docker-compose.yml` 提供 API、PostgreSQL、Redis 与健康检查，是单机容器编排，不等同于高可用集群。真正高可用需要多 API 副本、共享 Redis/PostgreSQL、负载均衡、备份和故障演练。

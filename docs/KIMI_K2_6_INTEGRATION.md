# Kimi K2.6 适配器与事实边界

仓库保留了 Kimi K2.6 的服务端适配器和只读 `knowledge_search` Function Calling 编排器。默认公开聊天不调用模型；设置 `INTENT_CLASSIFIER_ENABLED=true` 并配置服务端密钥后，聊天问题可发送给 Kimi 做受限意图分类，但不会让模型生成知识库未命中的事实答案。

这是刻意的事实安全策略：如果规则、固定 FAQ 和知识库都没有可确认资料，系统返回“当前知识库未找到可以确认的资料”，并推荐人工客服。这样不会用看似流畅但无法验证的文字冒充答案。

## 保留的适配器

- `backend/app/kimi.py`：Kimi Chat Completions 客户端，服务端 Bearer 密钥、`max_completion_tokens` 和关闭思考模式的配置。
- `backend/app/orchestrator.py`：只声明一次只读 `knowledge_search` 工具；不暴露订单、退款、投诉、Redis 或密钥。
- `backend/app/model_router.py`：预留中文端侧 Qwen 和 Kimi 的路由能力。
- `backend/app/intent_classifier.py`：可选的 Kimi 意图分类；仅接受固定 JSON 类别和置信度，不提供业务工具。

Kimi 的接口和 tools/Function Calling 支持以 [Kimi Chat Completions 文档](https://platform.kimi.com/docs/api/chat) 为准；K2.6 的关闭思考模式可见 [K2.6 快速开始](https://platform.kimi.com/docs/guide/kimi-k2-6-quickstart)。

## 未来启用条件

未来若用模型生成客服答复，只能让它依据已经检索到的、随响应返回的来源片段做受控改写或翻译；不得允许模型自由回答未知问题。启用前至少应新增“回答中的每个事实均被引用片段支持”的 Golden QA，并保留模型失败时的拒答转人工策略。

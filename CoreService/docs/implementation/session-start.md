# 首条消息创建会话

[返回索引](../README.md) · [任务清单](task-list.md)

## 框架核对

2026-09-18 使用 docs-langchain 和 reference-langchain MCP 核对。LangSmith 平台发布记录提到自动线程标题，但本项目使用的 Python OSS LangChain/LangGraph 未提供可直接代替业务会话创建的专用函数。平台 thread API 也不负责本服务的 Session、消息、权限和工作副本事务。

复用现有 `StructuredJobModel`，底层使用 LangChain `create_agent`、原生结构化输出和异步调用；不引入 Deep Agents 或远端 LangSmith 服务。引用：[平台发布记录](https://docs.langchain.com/langsmith/self-hosted-changelog)、[create_agent](https://reference.langchain.com/python/langchain/agents/factory/create_agent)、[异步模型调用](https://reference.langchain.com/python/langchain-core/language_models/chat_models/BaseChatModel/ainvoke)。

## 新契约

POST `/api/v1/sessions` 改为 `createSessionFromMessage`，请求必须包含 `input: UserInput`；客户端不再传 `title`。工作区、执行模式、主 Agent 和模型选择保持原有配置语义。

服务先用选定模型根据首条消息生成短标题，再在同一业务事务中保存 Session、原始首条消息、Turn、排队 Run、冻结配置、工作副本 Job 和幂等响应。返回 201，响应为 `session`、`run` 与 `title_usage`。`session.title` 为生成的标题，客户端直接使用 `run.run_id` 订阅执行；不得再次发送同一首条消息。

标题生成显式关闭远程 tracing，不调用工具，不写入聊天历史，不向标题模型注入项目文件或记忆。模型不可用、超时、无效标题、准备期间配置变化均使请求失败，不留下空会话或半条任务；不会悄悄退回客户端截断标题。标题调用的实际/未知用量单独返回，不混入首轮 Run 的用量。保存成功后的同键重放不再次调用模型。

保留内部会话种子操作用于历史导入、分叉和测试准备；不暴露可跳过首条消息的 HTTP 入口。旧 POST 空会话请求和客户端提供标题的请求被拒绝。已有会话的 GET、PATCH、追加 turns、历史导入和分叉语义保持各自用途。

## 交付边界

本轮代码只在 CoreService 内修改。StudioClient 的旧两步创建流程必须按新契约迁移；不保留旧协议兼容分支。人工改名仍可使用 PATCH session，标题不会被后续消息自动覆盖。


标题调用仅接收最多 4,000 字符的文本前缀、图片及附件文件名/媒体类型；原始首条消息完整保存。超时 60 秒，标题非空单行、最多 80 字符，不回退为占位标题。图片可先无 session_id 上传；主要标题模型须具备 vision，标题回退候选筛掉无 vision 的模型。用量独立返回，未知计数保持 null。

同一进程同一幂等键串行处理，接受响应在事务内保存；成功重放不会重复生成标题。生成期间配置变化返回 409。提交前崩溃/取消不会留下会话，但远端调用可能计费，不能承诺远端恰好一次；提交后的 Run 由服务拥有。失败的副本准备沿用显式 Job 恢复。

详见 [API 参考](../api/api-reference.md#createsessionfrommessage) 和 [破坏性变更](../api/breaking-changes.md#rc67--rc68首条消息创建会话)。

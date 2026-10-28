---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Contextual Generate 接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-16，I07m3ad。ChatContextual 通过固定的 `langchain-contextual 0.4.5` 和 `contextual-client 0.4.0` 接入。LangChain 包要求旧版客户端，不能直接替换为研究时看到的 0.11.0。41 包 Windows x64/Python 3.12 完整哈希锁已安装，核心环境保持独立。

配置使用 `integration_id=chatcontextual`、`protocol=contextual_generate`、已安装的 `sdk_runtime_ref`、明确 `base_url` 和凭据引用。官方端点根为 `https://api.contextual.ai/v1`，原生客户端调用其 `/generate`。模型名称由用户配置，不局限于 LangChain 旧类注释里的 v1。

服务复用 ChatContextual 的输入构造和 Contextual 原生异步 Generate 客户端，替换默认环境读取和自建同步客户端。系统消息按原顺序汇入 `system_prompt`，普通对话保留顺序与完整历史，纯文本块转为原生字符串；输出额度映射 `max_new_tokens`。知识参数沿用原生默认 `[""]`，现有上下文和记忆仍通过已准备的消息/系统指令提供，本接入不新增 Contextual 托管知识库或 Agent 管理功能。

官方 Generate 契约返回完整的 `response` 文本，没有官方流式、图片、工具调用、思考强度、结构化 Schema、用量或模型列表承诺。完整响应到达后才发送消息块；不存在的用量保持未知。模型发现 API 返回 422 `model_capability_unsupported`，用户应显式配置模型名称。

服务不使用目录能力标注阻止用户设置。对于用户明确声明的自定义 Generate 端点，图片内容保留原样，思考强度、工具 Schema、结构化 Schema 等参数经 SDK `extra_body` 透传。实际端点必须实现这些扩展，否则按真实响应失败；不声称官方端点支持这些能力。若端点实际返回公开 reasoning 或标准工具调用扩展，按原始内容投影，工具仍交给核心 Agent 权限与执行流程。本文的扩展测试使用模拟自定义端点，不能作为官方功能证明。

API rc.58 新增协议枚举 `contextual_generate`，151 个操作、113 条路径、306 个 Schema 不变。严格枚举客户端即使只读取内置目录，也要更新协议类型；旧 Provider 请求和序列化不变。该协议只允许与已安装的内置 Contextual SDK 配套。

已验证真实 SDK 进程下的多轮文本、系统指令、原生 URL/认证、未知用量、HTTP 错误类别、非法响应、取消/撤销、自定义图片/思考/工具续轮，以及 HTTP Run/Context 和无模型发现时的明确拒绝。真实账号和其他平台见[用户验收](../../verification/core-service/user-acceptance.md)。

依据：[Contextual Generate 官方契约](https://docs.contextual.ai/api-reference/generate/generate)、固定版本包源码，以及 docs-langchain 返回的 [LangChain 目录](https://docs.langchain.com/oss/python/integrations/chat)。接口限额与模型可用性应由实际端点和用户 Profile 配置决定，不把网页某日列出的模型版本或限额硬编码为永久能力限制。

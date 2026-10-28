---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Vertex Gemini 与 Anthropic 接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-16，I07m3ag。接通 `ChatVertexAI` 和 `ChatAnthropicVertex`，固定 `langchain-google-vertexai 3.2.4`、核心消息转换版本和关键客户端；两个 Windows x64/Python 3.12 完整锁各有 72 包，实际独立环境已安装。

配置分别使用 `integration_id=chatvertexai` / `chatanthropicvertex`、`protocol=google_vertex` / `anthropic_vertex`、对应已安装 `sdk_runtime_ref`，以及明确的 `vertex.project`、`vertex.location`、`vertex.api_version`。API 版本可选 v1/v1beta1，默认 v1。`base_url` 是用户指定的 API 根，例如 `https://us-central1-aiplatform.googleapis.com`；服务不根据环境变量自动猜项目或切换区域。Profile.name 是单个 publisher model ID，可包含版本日期中的 @，不能用路径覆盖项目或 publisher。

项目、区域、API 版本参与项目激活摘要和运行配置冻结。请求地址固定为所选根下的 `/{api_version}/projects/{project}/locations/{location}/publishers/google/models/{model}:streamGenerateContent` 或 Anthropic 的 `publishers/anthropic/models/{model}:streamRawPredict`。Gemini 使用 REST SSE，Anthropic 使用原生 AsyncAnthropicVertex 与其消息转换；两者 HTTP 均由核心代发和实时授权。

当前凭据引用是外部管理的 Bearer token，每次请求重新读取，不向 worker 传递真实 token。自动 ADC 获取/刷新、工作负载身份及管理端目录发现仍是独立待实现项；不能把这个阶段写成云身份功能已全部完成。模型发现返回明确的 422 model_capability_unsupported，按当前推理权限显式配置 publisher model，避免擅自使用额外管理权限。

Gemini 保留原生请求/响应转换，使用当前 beta 消息类型进行序列化，再发送到用户选择的 REST API 版本。这样避开旧类 v1 路径删除 thought_signature 的行为；工具续轮已验证签名回传。`reasoning_effort` 映射到 thinkingConfig.thinkingLevel，大小写转换为 API 枚举；实际模型决定支持哪些档位。Anthropic 映射 output_config.effort，并与结构化 output_config.format 合并。用户声明的图片、工具和 Schema 能力优先于目录静态标注。

标准图片块、内联数据和 HTTP 图片 URL 均保留。Gemini 的 URI 表示与 Anthropic 的 URL source 不在 SDK 内另行下载；实际端点若只支持 base64，应使用核心附件输入产生的内联数据。没有隐式 GCS/本地文件读取。公开思考使用原生标准内容转换，保留签名和工具关联；不生成供应商未公开的思考内容。

原始用量与内容投影分开：Gemini 按实际最终计数校验总和，Anthropic 合并起始信息与最终实际计数，最终提供的输入量优先。缺少、非法或不一致的计数保持未知。没有终止信息的流和错误流不能成为成功回答。取消释放正在执行的请求和原生客户端。

API rc.61 新增 VertexOptions、ProviderDefinition.vertex 和两个协议枚举，Schema 306 → 307；151 操作、113 路径不变。严格字段/枚举客户端读取新目录或配置新类型前须更新生成代码，旧类型省略新字段后的序列化和激活摘要不变。没有数据库迁移。

验证覆盖真实 SDK 进程、图片不另发请求、项目/区域/认证路径、签名工具续轮、结构化结果、公开 reasoning、实际及未知用量、流中断、取消、HTTP Run/Context、协议拒绝与 SDK 版本；真实 Google Cloud 项目和其他平台见[用户验收](../../verification/core-service/user-acceptance.md)。来源：docs-langchain/reference-langchain 资料与固定包源码，以及 [Vertex 流式推理](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/reference/rpc/google.cloud.aiplatform.v1)、[工具调用与思考签名](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/multimodal/function-calling)、[Claude 请求路径](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/partner-models/claude/use-claude)。本机模拟通过不代表真实账号验收通过。


2026-09-16 后续更新：本页记录初始明确端点接入阶段；自动身份获取与刷新已由 [I07m3am](cloud-identity.md) 完成。当前 V1 继续使用明确推理端点，模型管理目录、项目连接发现和部署不由身份配置自动开启。

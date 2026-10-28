---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Abso 路由接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [API 兼容性](../../reference/api/breaking-changes.md)

2026-09-16，I07m3ac。目录中的 ChatAbso 已接入原生 `langchain-abso 0.1.3`，完整 Windows x64/Python 3.12 锁包含 40 个包，核心环境不安装这些依赖。

配置选择 `integration_id=chatabso`、`protocol=openai_chat`、实际已安装的 `sdk_runtime_ref`，明确提供网关 `base_url`、凭据引用和 `abso.fast_model` / `abso.slow_model`。模型 Profile 的 name 是这条路由的名称；实际候选由两个路由字段决定。上下文窗口应按两者共同可用的额度设置。修改任一候选会使项目授权失效，运行中的旧目标保持冻结。

原生 SDK 将请求固定发到明文地址，并直接读取环境变量。服务改为使用用户明确配置的端点、受控异步 HTTP 和实时凭据，复用原生消息转换；不会读取 worker 的环境密钥。路径为端点根下的 `/chat/completions`，请求保留原生 `fastModel` / `slowModel`，补齐原生类声明却没有派发的输出上限、思考强度，以及实际调用的工具和结构化 Schema。

原生接口返回完整 Chat Completion，服务在完整响应到达后投影一个消息块，随后单独结算用量。不逐字符模拟流式输出，不额外补写 stop 字符。保留公开 reasoning、标准工具 ID 与参数、图片内容和完整工具续轮历史；实际能力取决于网关和两个候选模型，静态目录标签不阻止用户声明能力。请求失败、非法响应和不完整用量不会变成空成功或零用量。

未配置默认端点，以免从旧包源码推断今天可用的公共网关地址。模型列表只能查询所配置网关实际提供的兼容 `/models`；没有该资源时正常失败，不把路由配置伪装成官方发现结果。

API rc.57 新增 `AbsoOptions` 和可选 `ProviderDefinition.abso`，旧类型省略该字段后序列化不变；仅 ChatAbso 必须提供非空的两个候选名称。151 个操作、113 条路径不变，Schema 增至 306。严格响应模型客户端使用新类型前应更新生成代码。

验证包含真实安装的原生 SDK 进程、HTTP Run/Context、工具两轮、图片与 detail、思考参数/公开输出、结构化结果、错误分类、取消与撤销、配置往返和激活摘要。使用本地模拟端点，真实路由服务与其他平台按[用户验收](../../verification/core-service/user-acceptance.md)执行。

来源：通过 docs-langchain 核对 [LangChain 目录](https://docs.langchain.com/oss/python/integrations/chat)，通过 reference-langchain 核对 [BaseChatModel](https://reference.langchain.com/python/langchain-core/langchain_core/language_models/chat_models/BaseChatModel) 的完整响应/流式默认语义；实际参数及转换来自固定版本 [langchain-abso](https://pypi.org/project/langchain-abso/0.1.3/) 源码。上游源码的限制与服务补充已在上文区分。

---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# LiteLLM 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md#providers)

2026-09-15，I07m3o。ChatLiteLLM 已通过独立原生 SDK 接入，使用用户明确配置的 OpenAI 兼容聊天端点。它不会替代尚待接入的其他云 SDK，也不启用 LiteLLM Router、隐式 fallback 或环境中的云凭据。

```powershell
zeekagent provider-runtime install chatlitellm --data-dir C:\path\to\service-data --proxy-env ALL_PROXY
```

不需要代理时省略最后两个参数。Windows x64 / Python 3.12 完整锁共 75 包，固定 langchain-litellm 0.7.1、litellm 1.100.1、openai 2.54.0、langchain-core 1.6.3；实际安装通过。较大依赖仍在安装时下载，核心环境不变。首次安装失败后按真实隔离环境验证并重新安装成功，没有将失败环境激活；没有确认首次失败的具体原因。

LangChain 类与接口通过 docs-langchain/reference-langchain MCP 核对，固定版本行为以官方发行包源码和真实进程为证据：[ChatLiteLLM 参考](https://reference.langchain.com/python/langchain-litellm/langchain_litellm/chat_models/litellm/ChatLiteLLM)、[发行包](https://pypi.org/project/litellm/1.100.1/)。

接入基于原生 ChatLiteLLM 和 LiteLLM completion 流程，向 LiteLLM 注入服务拥有的原生 OpenAI 客户端。逐请求授权、动态凭据、目标路径、取消和超时仍归核心服务；SDK 使用非秘密占位凭据。显式选择 openai 路线，不根据模型前缀寻找其他 Provider；没有默认 base_url，必须由用户配置。

reasoning_effort、图片、工具和结构化结果仍按原生请求与用户模型能力处理。固定版本中的 `_skip_responses_api_bridge` 钩子关闭模型名触发的自动 Responses 转换，使协议由 Provider 配置决定；外层路径检查仍保留。`gpt-5.4` 搭配思考和工具在自定义 Chat 端点已验证。这个内部钩子仅在已审核版本使用，安装与运行均有版本门槛。

部分前缀具有 LiteLLM 内部语法，例如 `openai/` 和 `responses/` 会被库剥离。服务在底层客户端发出请求前检查实际 model 字段，若与冻结名称不同则明确拒绝，不静默改名；可改用端点的实际模型名，或选择不使用 LiteLLM 路由规则的已有协议客户端。`anthropic/custom-model`、`local/custom-model` 等明确名称在自定义 Chat 端点的真实 Agent 工具续轮已验证。

公开 reasoning 保留原生内容；用量只采信底层 Provider 返回的记录。LiteLLM 的计数器、动态成本表下载、消息/流日志和遥测关闭，不将库的自动估算或补充值作为真实用量。完整一致记录结算一次，缺失/矛盾记录保持未知；核心已有的上下文估算仍正常工作。独立环境不是操作系统沙箱，SDK 仍是用户明确安装的受信任代码。

28 个不同新增参数/专项场景与 20 个目录回归，共 48 项分批验证：原生流/工具/Schema/图片、取消/撤销/错误、公开思考、原始用量与未知值、依赖版本、带前缀模型、禁止自动切换协议及禁止改名。测试入口：[原生矩阵](../../../../CoreService/tests/integrations/test_common_sdk_models.py)、[模型与用量边界](../../../../CoreService/tests/integrations/test_litellm_sdk.py)、[用量/分片工具](../../../../CoreService/tests/integrations/test_client_sdk.py)、[HTTP 对话](../../../../CoreService/tests/api/test_common_sdk_providers.py)。实际账号及其他平台未验收。

目录为 56 available / 27 pending、43 SDK、13 项核心客户端、59 条目/协议组合，修订 2026-09-15.2。API 仍为 rc.54、151 操作/113 路径/304 Schema，无字段或数据库迁移；目录缓存与降级边界见[兼容性记录](../../reference/api/breaking-changes.md)。发布剩余仍暂估 12%–22%、7–12 开发人日（环境齐备）。

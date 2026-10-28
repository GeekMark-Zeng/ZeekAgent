---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Fireworks、Together、xAI 与 Perplexity 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装与运行](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md) · [任务清单](../core-service/implementation.md)

2026-09-14，I07m3d：新增四种原生 SDK 接入，内置目录由 19 available / 64 pending 更新为 **23 available / 60 pending**。12 个接入使用独立 SDK worker，其他 11 项继续复用原受控客户端；总计 26 种条目/协议组合。原来已接通的类型与核心依赖版本保持不变。

## 安装与端点

| integration_id | 原生类与精确包版本 | SDK 锁内包数 | 支持协议 | base_url 示例 |
|---|---|---|---|---|
| chatfireworks | langchain-fireworks 1.6.1 / ChatFireworks | 46 | openai_chat | https://api.fireworks.ai/inference |
| chattogether | langchain-together 0.4.0 / ChatTogether | 47 | openai_chat | https://api.together.xyz/v1 |
| chatxai | langchain-xai 1.3.0 / ChatXAI | 47 | openai_chat | https://api.x.ai/v1 |
| chatperplexity | langchain-perplexity 1.4.1 / ChatPerplexity | 35 | openai_chat、openai_responses | https://api.perplexity.ai |

本批锁为 Windows x64 / Python 3.12，完整 wheel SHA-256 来自实际解析结果，安装时逐包校验。Fireworks SDK 固定 fireworks-ai 1.2.11，Perplexity SDK 固定 perplexityai 0.43.5；四份锁使用 langchain-core 1.6.3。Together/xAI 的 OpenAI 依赖也留在独立环境中，不更新核心 uv.lock 或 requirements.lock.txt。

沿用既有命令，下面的 ID 可换成表中任一项：

```powershell
zeekagent provider-runtime validate chatfireworks
zeekagent provider-runtime install chatfireworks --data-dir C:\path\to\service-data
```

安装后把真实输出的 sdk_runtime_ref 写入 ProviderDefinition。安装不自动创建 Provider、不自动填写密钥或模型能力；依赖仍在安装阶段下载，核心 wheel 不包含这些 SDK 包或模型权重。其他操作系统需要各自审核过的平台锁，本批没有把 Windows 安装成功标为跨平台通过。

Fireworks 的新 SDK 会在显式 base_url 后添加 `/v1/chat/completions`，因此本接入使用 `/inference` 根路径，不能照搬自定义 OpenAI 接入常用的 `/inference/v1`。Together/xAI 在配置的 `/v1` 后添加 `/chat/completions`。精确实际路径受核心服务检查，不能因 SDK 换路径而放宽整个主机的请求权限。

## Perplexity 两种协议

- `openai_chat`：调用 `/chat/completions`，适合用户明确配置的 Chat Completions/Sonar 模型。图片按该端点和具体模型能力声明启用；本批验证的是格式转换与派发，不保证每个 Sonar 模型支持图片或函数工具。
- `openai_responses`：调用 `/v1/responses`，原生 SDK 使用 Responses（Agent）API。函数工具需要相应的工具模型，例如用户自行选择的带提供方前缀的模型 ID。调用 ID、函数结果和结构化响应都通过原生 SDK 转换。
- 两种模式均显式设置 use_responses_api，禁止 SDK 因消息或工具自动改变协议；该设置由服务从 Provider.protocol 生成，不增加任意 SDK 参数入口。
- 锁定 SDK 的 Responses 路线不支持强制 tool_choice；显式强制选择会返回原生失败，且不会联系端点，不能静默删除这个参数后伪报成功。reasoning_effort 也受 SDK 与具体模型允许值约束。

用户声明的 vision、tool_calling、structured_output、reasoning、窗口和输出上限继续决定服务如何构造调用；LangChain 目录上的静态多模态标签不参与硬性禁用。真实端点不支持时保留失败，而不是伪造成功或更换 Provider。

## 复用范围与必要补充

模型、流式解析、工具绑定、SDK 异常、JSON Schema 输出和 Agent 循环继续使用原生实现。Fireworks/Perplexity 使用 SDK 的公共自定义 HTTP 客户端参数，Together/xAI 使用其原生 OpenAI 客户端入口；HTTP 仍由核心代发、逐请求复核凭据和目标，worker 仅收到占位凭据，SDK 内部重试关闭。

锁定版本存在三处内容处理缺口，已通过实际 SDK 测试复现后做局部适配：

1. Fireworks 流式转换遗漏 reasoning_content。围绕注入的原生完成资源观察公开 delta，并在原生生成块上补齐标准 reasoning；原生 SDK 仍解析完整响应并管理请求。
2. Together 继承的 OpenAI 基类不提取 Together 的 reasoning 字段。只覆盖其原生块转换钩子，保留公开 reasoning/reasoning_content 和原文本、工具、用量；这是按锁定版本验证的局部兼容点，更新 SDK 时须重新核对。
3. Perplexity 未转换 LangChain 标准图片块。先复用 LangChain convert_to_openai_messages，再映射到 Chat 的 image_url 或 Responses 的 input_text/input_image。公开 reasoning_steps 同时保留原结构，并以原样 JSON 文本发布标准 reasoning 块，客户端通过已有消息/SSE 即可读取。

没有复制整套 Provider 客户端、SSE 解析器或 Agent 循环，也未引入 Deep Agents。取消与流关闭继续由已有 HTTP 和进程树所有权收束。

## API、模型发现与验证边界

沿用 `/api/v1/provider-integrations`、`/providers`、`/sessions/{id}/turns`、Context、消息和运行 API。新增的是目录状态、可选类型和 SDK 执行路线，没有新增 HTTP 路径、字段或协议枚举；OpenAPI 仍为 rc.52、151 操作 / 113 路径 / 302 Schema。配置和旧客户端影响见[兼容性记录](../../reference/api/breaking-changes.md)。

本批没有新增 Fireworks 账号级或 Perplexity 专用模型目录适配。既有 models/discover 继续按配置的协议尝试受控列表端点；是否成功取决于服务提供的列表接口，失败时仍可手动声明 ModelProfile。不能把聊天接入成功理解为已实现每家官方所有模型列表 API。

已实际安装四个环境，验证 28 个新增 SDK 执行场景；API/新协议路线/目录/环境及专用内容共 54 项，原有 SDK 和 HTTP 回归 69 项，合计 **151 个不同定向场景分批通过**。覆盖图片与强度、公开 reasoning、函数循环、结构化输出、取消、限流/无内部重试、撤销、五种条目/协议 HTTP 运行及 Context；Perplexity 的 reasoning 已核对公共历史读回。wheel 实际构建并核对锁和辅助模块字节，独立解释器从 wheel 读取四份内置锁成功。云模型返回使用模拟 HTTP，不作为真实付费账号或端到端模型效果验收。

构造与行为已通过 docs-langchain/reference-langchain 和实际安装 wheel 源码核对：[ChatFireworks](https://reference.langchain.com/python/langchain-fireworks/chat_models/ChatFireworks)、[ChatTogether](https://reference.langchain.com/python/langchain-together/chat_models/ChatTogether)、[ChatXAI](https://reference.langchain.com/python/langchain-xai/chat_models/ChatXAI)、[ChatPerplexity](https://reference.langchain.com/python/langchain-perplexity/chat_models/ChatPerplexity)。Together 的公开 reasoning 字段依据[官方文档](https://docs.together.ai/docs/inference/chat/reasoning)。

---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 社区 Provider 与 LangChain 0.3 兼容

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md) · [任务清单](../core-service/implementation.md)

2026-09-14，I07m3h：接入 AIMLAPI、Crusoe、Featherless AI 和 Doubleword，并验证首批旧 LangChain 依赖组合。目录修订为 2026-09-14.5，83 项中 **35 available / 48 pending**；24 项使用 SDK worker，另外 11 项复用既有客户端，共 38 种条目/协议组合。

## 按需安装

| integration_id | 原生包及版本 | langchain-core / langchain-openai | 锁内 wheel 数 | base_url 示例 |
|---|---|---|---|---|
| chataimlapi | langchain-aimlapi 0.1.3 | 0.3.86 / 0.3.35 | 48 | https://api.aimlapi.com/v1 |
| chatcrusoe | langchain-crusoe 0.2.2 | 1.6.3 / 1.6.2 | 41 | https://api.inference.crusoecloud.com/v1 |
| chatfeatherlessai | langchain-featherless-ai 0.1.2 | 0.3.86 / 0.3.35 | 40 | https://api.featherless.ai/v1 |
| chatdoubleword | langchain-doubleword 0.2.1 | 1.6.3 / 1.6.2 | 44 | https://api.doubleword.ai/v1 |

四份锁均为 Windows x64 / Python 3.12，包含完整版本及 wheel SHA-256，并已实际安装。OpenAI SDK 为 2.54.0；核心服务的 LangChain/LangGraph、uv.lock 和 requirements.lock.txt 不变。不会为了接入旧包而降级核心服务。

```powershell
zeekagent provider-runtime validate chataimlapi
zeekagent provider-runtime install chataimlapi --data-dir C:\path\to\service-data
```

可换成表中任一 ID。安装完成后，将真实 sdk_runtime_ref 保存到已有 ProviderDefinition，同时明确填写 base_url、凭据引用和模型声明。四种接入均使用 openai_chat；依赖在安装时下载，核心 wheel 只附带桥接和锁，不包含这些 SDK 或模型权重。

## 旧框架的输入与输出

AIMLAPI/Featherless 的包约束仍要求 LangChain 0.3。原始桥接传入现代 profile/output_version 时会失败，标准图片格式也不能直接使用。兼容层按原生 BaseChatModel 实际字段处理这两个服务内部参数，保留旧 SDK 的原生输出格式；模型能力、思考强度、上下文窗口和权限仍由核心服务的冻结 Profile 决定。

worker 仅转换本次调用的输入：把现代图片来源映射到旧标准数据块，再调用该版本官方 convert_to_openai_messages。文本内部索引不进入远端请求；AI 中的公开 reasoning 不重新作为提示注入，已在 tool_calls 元数据中表示的工具块不重复发送。无法配对元数据的工具块明确失败，不静默删除。函数名称、参数、ID、工具返回值及原始历史保持不变。

原生 SDK 继续执行流式解析、工具绑定、JSON Schema 和异常处理。旧版消息通过已有有界 JSON 通道返回核心，再进入当前 LangGraph/create_agent 执行链；没有新增 Agent 循环，也不把这一验证推广为全部 LangChain 0.3 包均已支持。

## 四种接入的具体边界

- **AIMLAPI**：显式注入受控根客户端与完成资源，避免原生 Schema 路线缺少 root_async_client；保留 SDK 默认归属请求头。worker 使用非模拟模式的占位身份，真实凭据由核心替换。即使用户凭据值恰为 SDK 的 dummytoken 哨兵，也必须联系真实配置端点并报告其错误，不回显伪造答案。
- **Crusoe**：将用户 base_url 映射到 crusoe_api_base，提供完整受控客户端，避免原生构造忽略 HTTP 注入或使用另一个默认基址。没有新增专用 project_id 配置，也不从环境隐式添加项目归属。
- **Featherless AI**：实际类名为 ChatFeatherlessAi，补齐原生 Schema 所需根客户端。图片和消息使用已验证的旧版本投影；已有 reasoning_content 转换直接复用 SDK。
- **Doubleword**：只接入实时 ChatDoubleword，不启用 Batch/Async 类、文件上传或远端排队。显式提供 worker 身份，不读取用户 ~/.dw/credentials.toml。按所核对的 SDK 行为不主动增加 stream_options；未返回用量时保留不可用，不猜计数。

AIMLAPI、Crusoe、Doubleword 原生转换遗漏公开 reasoning 字段的问题，经测试复现后使用已有局部转换钩子补齐。reasoning_effort 依模型配置传递，未设置时保留端点默认；是否接受具体档位由模型决定。目录的静态多模态标签仍不作为硬性拒绝依据，图片实际支持由用户声明及端点能力共同决定。

## API、模型发现及验证

沿用 Provider 目录、Provider CRUD、Turn/Run、Context、消息和 models/discover Job；无新增公共路径、字段或协议值。OpenAPI 保持 rc.52 的 **151 操作 / 113 路径 / 302 Schema**。目录状态、ETag 与新类型降级影响见[兼容性记录](../../reference/api/breaking-changes.md)。

模型发现继续使用受控 GET {base_url}/models，不自动创建 ModelProfile。模拟列表验证只能证明服务的发现 Job 与读回流程，不能代表已经获取真实账号的全部官方模型。未配置、端点拒绝或 SDK 不支持的模型仍报告实际失败。

通过实际安装的 SDK 进程验证文本/图片、思考、输出额度、工具续轮、Schema、取消/撤销、限流、旧版本消息投影和模拟模式防护。API、共享桥接回归、构建与静态检查结果见[实施记录](../core-service/implementation.md)。测试使用模拟 HTTP，不作为真实付费账号或 macOS/Linux/Docker 验收。

I07m3b 中的首批 0.3 组合已获得证据，自动依赖解析、其他旧 SDK/平台锁及完整联合验收继续。其余 48 项 Provider、特殊云认证和正式发布验收仍未完成。

## 核验来源

已通过 docs-langchain MCP 核对目录，reference-langchain MCP 检索原生类与 BaseChatModel；参考服务未收录部分社区类，使用维护者发布的精确 wheel 源码补充构造、旧数据块及流接口证据。

- [AIMLAPI 集成列表](https://docs.aimlapi.com/integrations/our-integration-list)与[0.1.3 包](https://pypi.org/project/langchain-aimlapi/0.1.3/)。
- [Crusoe LangChain 集成](https://docs.langchain.com/oss/python/integrations/chat/crusoe)与[0.2.2 包](https://pypi.org/project/langchain-crusoe/0.2.2/)。
- [Featherless 官方集成仓库](https://github.com/featherless-ai-integrations/langchain-featherless-ai)与[0.1.2 包](https://pypi.org/project/langchain-featherless-ai/0.1.2/)。
- [Doubleword 推理文档](https://docs.doubleword.ai/inference-api/intro-to-doubleword-inference)与[0.2.1 包](https://pypi.org/project/langchain-doubleword/0.2.1/)。
- [LangChain Core 0.3.86](https://pypi.org/project/langchain-core/0.3.86/)及[langchain-openai 0.3.35](https://pypi.org/project/langchain-openai/0.3.35/)。

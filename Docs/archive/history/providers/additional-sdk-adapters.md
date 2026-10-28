---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Cerebras、Nebius、SambaNova 与 Upstage 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md) · [任务清单](../core-service/implementation.md)

2026-09-14，I07m3e：四种接入从 pending 变为 available。目录修订为 2026-09-14.2，83 项中 **27 available / 56 pending**；16 个条目使用独立 SDK worker，另外 11 项使用既有受控客户端，共 30 种条目/协议组合。本阶段仅涉及 CoreService。

## 安装和配置

| integration_id | 精确原生集成包 | 锁内 wheel 数 | protocol | base_url 示例 |
|---|---|---|---|---|
| chatcerebras | langchain-cerebras 0.8.2 | 39 | openai_chat | https://api.cerebras.ai/v1 |
| chatnebius | langchain-nebius 0.1.3 | 39 | openai_chat | https://api.studio.nebius.ai/v1 |
| chatsambanova | langchain-sambanova 1.1.1 | 36 | openai_chat | https://api.sambanova.ai/v1 |
| chatupstage | langchain-upstage 0.7.7 | 46 | openai_chat | https://api.upstage.ai/v1/solar |

四份锁均为 Windows x64 / Python 3.12；包含完整依赖版本和 wheel SHA-256，安装只接受匹配的 wheel。SambaNova 使用 sambanova 1.12.1；另三种原生类继承 BaseChatOpenAI，独立环境使用 langchain-openai 1.6.2、openai 3.13.0；四种均使用 langchain-core 1.6.3。核心依赖、uv.lock 和 requirements.lock.txt 不变。

```powershell
zeekagent provider-runtime validate chatcerebras
zeekagent provider-runtime install chatcerebras --data-dir C:\path\to\service-data
```

可把 chatcerebras 换成表中任意 ID。安装完成后，将输出的 sdk_runtime_ref 写入现有 ProviderDefinition，并明确提供 base_url、凭据引用和 model_profiles。validate 不表示安装就绪；安装不会创建 Provider 或选择模型，也不会下载模型权重。需要安装代理时沿用显式 --proxy-env，模型请求不继承安装代理。

较大的 SDK 依赖仍在安装阶段下载，核心 wheel 只附带桥接代码和小型锁文件。Upstage 的依赖包包含文档解析及分词工具，但服务仅开放聊天调用，不开放原生文件解析参数，也不调用 SDK 的分词器下载。核心上下文估算继续使用现有统一策略。

## 原生调用与内容适配

四种接入继续使用原生模型的 astream、bind_tools、消息与错误解析，以及已有 LangGraph/create_agent 循环。每次请求通过核心服务校验冻结目标、实时权限和凭据，worker 只收到占位凭据；禁止原生同步请求绕开受控传输，并关闭 SDK 内部重试。

原生类会在 base_url 后追加 /chat/completions。Upstage 示例中的 /v1/solar 必须保留；其他端点也按用户明确配置的前缀执行，不自动改为其他厂商或 Responses 协议。

真实 SDK 场景先复现了以下缺口，再做局部修补：

1. **Nebius JSON Schema**：锁定类只保存 chat.completions 资源，继承的结构化流实现访问 root_async_client 时失败。通过公开构造参数注入同一受控根客户端及完成资源，使原生 Schema 流正常执行。
2. **Cerebras/Nebius/Upstage 公开 reasoning**：Cerebras 异步路径和 Nebius 没有提取相应公开 delta；Upstage 保留附加字段但未投影为标准输出块。共用已验证的原生块转换钩子，补齐 reasoning/reasoning_content 标准块，同时保留文本、工具、用量和原生元数据。SambaNova 已有相应原生转换，直接复用。
3. **SambaNova 图片**：原生转换会原样发送 LangChain 标准图片块。复用 LangChain convert_to_openai_messages，将文本/图片转为端点所需的 text/image_url；不自行实现图片编码器，也不修改工具调用与结果身份。
4. **流式用量**：SambaNova 显式设置 stream_options.include_usage，另三种设置原生 stream_usage。未返回用量时仍按现有未知用量规则处理，不把缺失量当零。

共享桥接回归还发现既有 Perplexity 工具续轮问题：标准 v1 tool_call 内容块被送进图片转换器而失败。同一捕获消息在此前提交的转换器中也能复现。现在保留工具调用消息，交给原生 SDK 按 tool_calls 元数据转换，函数及结果 ID 不变；SambaNova 的同类消息也走此路径。

本批四种 SDK 均传递 reasoning_effort；未设置时不强制指定档位。Cerebras 0.8.2 仅接受 low/medium/high，其他档位在派发前报原生 ValidationError，不静默替换。其他 SDK 与真实端点允许值仍取决于具体模型，不能保证任意档位都有效。

文本和图片依用户配置的 vision 与具体模型能力启用。LangChain 目录的静态多模态标签不参与硬性拒绝；测试证明标准图片能够正确到达配置端点，并不证明厂商所有模型均能理解图片。公开 reasoning 只来自实际返回字段，不推测隐藏内容。

## API 与模型列表

沿用 Provider 目录、Provider CRUD、Turn/Run、Context、消息和 models/discover Job。没有新路径、公共字段或协议枚举；OpenAPI 保持 rc.52 的 **151 操作 / 113 路径 / 302 Schema**。新增目录状态、缓存 ETag 与降级限制见[API 兼容性记录](../../reference/api/breaking-changes.md)。

四种接入复用现有受控 GET {base_url}/models 列表客户端。已通过模拟列表响应验证发现 Job、结果存储及模型读回；真实端点是否提供这一接口、返回范围是否受账号限制，需要在线核验。没有为它们新增专用模型管理 API，不自动将发现结果写成 ModelProfile，不根据缺失字段猜测模型能力。

## 验证及剩余范围

四个独立依赖环境均已实际安装并通过导入校验；新增 SDK 场景覆盖图片格式、强度/输出上限、凭据所有权、函数调用循环、Schema 输出、取消、撤销、公开 reasoning、限流与禁止隐式重试。公共 HTTP 场景检查运行成功、真实用量、Context、reasoning 历史以及模型发现 Job。另有未设强度和 Cerebras 无效档位验证。

共 **116 个不同定向场景分批通过**：新 SDK 的 28 个运行场景，67 个 API/目录/环境/专用内容场景，21 个已有 SDK 运行回归。失败后只复跑失败或因修复受影响的场景，不把重复运行累计成新场景。各批结果、静态检查和实际 wheel 核验记录在[实施记录](../core-service/implementation.md)。使用实际 SDK 进程配合模拟 HTTP，没有调用真实付费模型，也未将 Windows 安装成功记作 macOS/Linux 或 Docker 验收。其余 56 项 SDK、特殊云认证、旧依赖组合、其他平台锁和完整发布验收继续实施。

## 核验来源

已使用 docs-langchain MCP 查询目录/集成，reference-langchain MCP 查询 ChatCerebras 与 ChatUpstage 的原生接口；参考服务没有返回 ChatSambaNova 符号，按官方集成文档和实际 wheel 源码补充。精确版本与依赖来自维护者 PyPI 元数据和 wheel，保存的运行锁记录可复核摘要。

- [LangChain Cerebras 集成](https://docs.langchain.com/oss/python/integrations/chat/cerebras)与[原生 API](https://reference.langchain.com/python/langchain-cerebras/chat_models/ChatCerebras)。
- [Nebius 官方集成仓库](https://github.com/nebius/langchain-nebius)与[0.1.3 包](https://pypi.org/project/langchain-nebius/0.1.3/)。
- [LangChain SambaNova 集成](https://docs.langchain.com/oss/python/integrations/chat/sambanova)与[1.1.1 包](https://pypi.org/project/langchain-sambanova/1.1.1/)。
- [LangChain Upstage 集成](https://docs.langchain.com/oss/python/integrations/chat/upstage)与[原生 API](https://reference.langchain.com/python/langchain-upstage/chat_models/ChatUpstage)。

---
status: historical
reviewed: 2026-10-13
---

# MistralAI、Baseten 与 ClovaX 原生接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> Dated implementation record. Some defaults, interfaces and transition procedures are obsolete; this article does not define current behavior. See the [current implementation guide](../../../implementation/core-service/provider-runtime.md) and the documentation index.

后续更新：下方 NVIDIA 待办的标准 NIM Chat 构造/传输已在 I07m3g 完成，当前边界见[NVIDIA 接入](nvidia-sdk.md)；本文保留 I07m3f 的阶段记录。

[返回索引](../../legacy-documentation-home.md) · [SDK 安装与运行](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md) · [任务清单](../core-service/implementation.md)

2026-09-14，I07m3f：新增三个原生 SDK，目录修订为 2026-09-14.3。83 项内置条目中 **30 available / 53 pending**，19 项通过独立 SDK worker 执行，另外 11 项使用既有受控客户端，共 33 种条目/协议组合。该数字包含协议接入与历史别名，不等于厂商数量。

## 安装和端点

| integration_id | 固定集成包 | 完整锁内 wheel 数 | protocol | base_url 示例 |
|---|---|---|---|---|
| chatmistralai | langchain-mistralai 1.1.6 | 43 | openai_chat | https://api.mistral.ai/v1 |
| chatbaseten | langchain-baseten 0.2.4 | 40 | openai_chat | https://inference.baseten.co/v1 |
| chatclovax | langchain-naver 0.1.1 | 40 | openai_chat | https://clovastudio.stream.ntruss.com/v1/openai |

三份 Windows x64 / Python 3.12 哈希锁均已实际安装。锁内 langchain-core 为 1.6.3；Baseten/ClovaX 使用独立环境中的 langchain-openai 1.6.2 和 openai 3.13.0。MistralAI 使用 httpx 0.28.1 和 httpx-sse；核心依赖与锁文件不变。

```powershell
zeekagent provider-runtime validate chatmistralai
zeekagent provider-runtime install chatmistralai --data-dir C:\path\to\service-data
```

ID 可以换为表中任意项。validate 只校验计划；install 完成后，把返回的真实 sdk_runtime_ref 保存到现有 ProviderDefinition，并配置 base_url、凭据引用及模型声明。不会自动创建 Provider、查询模型或选择模型。

核心 wheel 只包含锁和桥接代码，SDK 及较大的依赖在安装时下载；不下载模型权重。Baseten 的依赖包含 performance client，但本接入使用原生 ChatBaseten 的 HTTP 路线，不开放该额外传输。Mistral 的 tokenizer 依赖也不意味着服务会下载其模型分词器，核心继续使用已有上下文估算机制。

Baseten 当前支持 Model APIs，以及用户明确提供的 OpenAI 兼容部署基址，例如服务实际提供的 /sync/v1；不接受任意 model_url 参数，不把 /predict 自动改成别的目标。ClovaX 使用 CLOVA Studio 的 /v1/openai 路线，不包含旧的专有接口。每种 SDK 最终调用配置前缀下的 /chat/completions，核心继续严格检查路径、主机、权限和实时凭据。

## 原生执行与兼容点

MistralAI 直接接收受控同步/异步 HTTPX 客户端。异步 SSE、工具绑定、九字符工具 ID 转换、标准图片、原生 thinking 块与 JSON Schema 仍由 LangChain 的 ChatMistralAI 实现。同步客户端拒绝外发；实际模型流由异步客户端经核心代发，保留原有任务超时和取消管理。

Baseten/ClovaX 使用各自的原生 OpenAI 客户端构造。Baseten 的流式工具片段合并、用量规整和公开 reasoning 转换直接复用锁定 SDK。ClovaX 导入时会修改它所在进程的 langchain_openai 转换函数，因此必须留在独立环境和 worker 中，不能导入核心服务进程。

测试先复现、随后修复了两个缺口：

- **Mistral HTTP 错误分类**：原生 HTTPStatusError 的状态码位于 response.status_code，旧桥接仅读取异常本身字段，导致鉴权/限流等被归成依赖错误。worker 现在读取公开响应状态并沿用统一分类；不跨进程发送异常字符串或敏感错误正文。400/401/403/404/422/429/500 已分别核验，429 不产生 SDK 内部重试。
- **ClovaX 公开 reasoning**：原生模块仅保存 thinking_content 附加字段，未形成标准输出块。复用已有的原生块转换钩子补齐公开 reasoning，原文字、用量及工具片段仍由 SDK 处理；没有复制 Provider 流解析器或 Agent 循环。

三种接入均传递用户设置的 reasoning_effort，未设置时不强行指定档位。Mistral 的公开思考使用原生 thinking 内容块；Baseten/ClovaX 的公开 delta 按对应原生或兼容转换进入标准 reasoning。实际允许档位和是否返回思考内容由具体模型/端点决定，不推测隐藏内容。

图片按照实际模型和用户的 vision 声明发送，LangChain 目录的静态多模态列不作为硬性拒绝。服务支持文本/图片输入的编码及受控派发，不保证每个厂商模型都能处理图片；端点拒绝时报告实际错误。函数工具、结构化输出与窗口/输出额度同样遵守冻结 ModelProfile。

## API、模型发现与验证

沿用 Provider 目录、Provider CRUD、Turn/Run、Context、消息和 models/discover Job，没有新增公共路径、字段或协议枚举。设计 OpenAPI 保持 rc.52 的 **151 操作 / 113 路径 / 302 Schema**。目录状态、ETag 和降级限制见[API 兼容性记录](../../reference/api/breaking-changes.md)。

模型发现继续使用现有受控 GET {base_url}/models。通过模拟列表响应验证 Job、结果持久化和读回；不会把发现结果自动变为手动 ModelProfile，也不猜缺失能力。是否能读到某个真实账号的完整官方模型列表，仍须以该端点实际列表接口为准。

本批通过实际安装的 SDK 进程验证流式输出、图片格式、强度/默认值、输出上限、凭据所有权、撤销、取消、工具循环、Schema 输出及错误分类。HTTP 场景验证 Run 成功、用量、Context、公开 reasoning 历史和模型发现 Job。共 124 个不同定向场景分批通过：27 个新增 SDK/错误场景、76 个 API/目录/环境/专用内容场景、21 个旧 SDK 错误分类回归；重复运行不累加。测试批次、构建及静态检查结果见[实施记录](../core-service/implementation.md)。模拟 Provider 不代表付费账号、真实推理效果、其他操作系统或 Docker 已通过验收。

## NVIDIA 的下一步边界

已核对 langchain-nvidia-ai-endpoints 1.4.3 的源码与完整依赖解析，但没有将 ChatNVIDIA 改为 available，也没有发布其安装锁。该 SDK 的剩余工作属于 I07m2b/I07m3b：

1. 构造过程会在部分模型/端点组合中同步读取 available_models，并可能按内置注册表替换模型别名或推理地址。需要把原生发现与目标选择纳入受控边界，保持用户明确模型和冻结目标的语义，不能仅在构造后再注入权限检查。
2. 同步传输使用 requests，异步流使用 aiohttp；当前 worker 的受控传输是 HTTPX。需要验证独立原生适配的连接、取消、关闭和错误状态，而不是直接赋一个不兼容 HTTPX 对象。
3. 部分原生错误转换只抛普通 Exception，需在真实响应边界保留可靠状态码，不能从带敏感信息的字符串猜错误分类。

这些是本服务尚待完成的接入工作，不表示 LangChain 的 ChatNVIDIA 不支持 Agent、工具或图片。当前若使用 NVIDIA 的兼容端点，可以按既有自定义协议 Provider 配置；这不等于内置 ChatNVIDIA 原生路线已经完成。

## 核验来源

通过 docs-langchain MCP 核对官方集成和 NVIDIA Provider 文档，通过 reference-langchain MCP 核对 ChatMistralAI/ChatNVIDIA 符号，并以精确 PyPI wheel 源码补足构造、流与转换细节：

- [MistralAI 集成](https://docs.langchain.com/oss/python/integrations/chat/mistralai)与[原生 API](https://reference.langchain.com/python/langchain-mistralai/chat_models/ChatMistralAI)。
- [Baseten 集成](https://docs.langchain.com/oss/python/integrations/chat/baseten)与[0.2.4 包](https://pypi.org/project/langchain-baseten/0.2.4/)。
- [CLOVA Studio 官方集成说明](https://guide.ncloud-docs.com/docs/clovastudio-dev-langchain)与[langchain-naver 0.1.1](https://pypi.org/project/langchain-naver/0.1.1/)。
- [NVIDIA Provider 文档](https://docs.langchain.com/oss/python/integrations/providers/nvidia)与[ChatNVIDIA API](https://reference.langchain.com/python/langchain-nvidia-ai-endpoints/chat_models/ChatNVIDIA)。

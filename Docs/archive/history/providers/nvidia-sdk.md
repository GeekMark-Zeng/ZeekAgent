---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# NVIDIA 原生模型接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md) · [任务清单](../core-service/implementation.md)

2026-09-14，I07m3g：ChatNVIDIA 已接入原生执行。目录修订 2026-09-14.4，83 项中 **31 available / 52 pending**；20 个条目使用 SDK worker，11 项使用既有受控客户端，共 34 种条目/协议组合。

## 支持范围与安装

| 配置 | 当前值或规则 |
|---|---|
| integration_id | chatnvidia |
| 原生模型 | langchain_nvidia_ai_endpoints.ChatNVIDIA |
| 固定 SDK | langchain-nvidia-ai-endpoints 1.4.3 |
| protocol | openai_chat |
| 建议 base_url | https://integrate.api.nvidia.com/v1 |
| 平台锁 | Windows x64 / Python 3.12，42 个 wheel 的精确版本与 SHA-256 |
| 独立环境 | langchain-core 1.6.3；不改变核心 uv.lock/requirements.lock.txt |

支持 NVIDIA 托管或自建 NIM 的标准 Chat Completions 流式端点。用户必须明确填写模型和基址；自建网关可使用自己的路径前缀，不自动追加 /v1。真实端点须提供该基址下的 /chat/completions，模型必须实际支持所声明能力。

```powershell
zeekagent provider-runtime validate chatnvidia
zeekagent provider-runtime install chatnvidia --data-dir C:\path\to\service-data
```

安装后将输出的 sdk_runtime_ref 保存到 ProviderDefinition，配置凭据引用和 ModelProfile。validate 不代表已安装；较大 SDK 依赖在 install 时下载，核心 wheel 只包含锁和桥接代码，不下载 NIM、GPU 驱动或模型权重。

本适配依赖锁定版本的内部构造入口，因此安装计划和运行时均检查 **1.4.3**。自定义平台锁也须使用该版本，其他 SDK 接入原有版本规则不变。升级 NVIDIA 包必须重新审核适配，不能只改锁内版本后继续执行。

## 模型与端点由服务配置确定

原生 SDK 的默认构造会在部分组合中同步发现模型，应用静态别名、推理地址及旧 VLM 类型。服务已经保存用户选择和冻结目标，因此不重复执行这一步：

- 继续调用原生 ChatNVIDIA 构造与原生低层客户端校验，但以一个短期构造钩子替代其发现/别名 finalizer；构造完立即恢复钩子。只在独立 worker 内操作，并严格绑定 SDK 版本。
- 禁用 SDK 隐式追加 /v1，核对原生客户端没有改变明确的模型和基址。已验证未知托管模型、SDK 注册过旧专用地址的模型，以及自定义路径和旧别名字符串均只联系配置目标。
- 不把 SDK 静态目录元数据作为模型能力来源；直接采用服务传入的 ModelProfile。未知模型不会触发额外发现；图片、工具和结构化结果仍取决于用户声明与真实端点。
- 原生同步请求明确拒绝。完整模型列表继续由显式 models/discover Job 通过受控 GET {base_url}/models 获取，不在构造模型时自动查询。

这是对接服务冻结目标语义所需的局部适配，没有将 ChatNVIDIA 替换成 ChatOpenAI，也没有使用 Deep Agents。该内部钩子属于明确的版本兼容点，不能推广为支持任意未来 NVIDIA SDK。

## 受控异步传输

NVIDIA 原生异步流使用 aiohttp 风格的 session 接口。worker 注入仅包含已用操作的适配器，将 POST 和响应流转交现有受控 HTTPX 客户端；不创建额外 aiohttp 外部连接。核心继续逐请求检查方法、精确路径、主机、冻结权限及实时凭据，真实密钥留在核心。

原生 SDK 仍解析 NVIDIA 流、工具调用、公开思考、结构化结果与完整用量。适配器只提供有界字节行读取及关闭管理；支持跨字节片段的 UTF-8、CRLF 和没有末尾换行的最后一行。单行上限为 4 MiB，超限明确失败；没有另写 SSE/Agent 解析循环。

HTTP 错误在原生 SDK 将其降为普通 Exception 之前保留真实状态码，沿用已有分类处理 400/401/403/404/422/429/500。禁止自动重定向和 HTTP 202 远端轮询，不改变目标或重复派发。200 流中的普通错误保留失败、关闭流且脱敏，不从错误字符串猜 HTTP 状态或伪造回复。

## 内容和用量补充

实际 SDK 测试先复现了三处差异，随后做最小修补：

1. **图片**：原生转换会直接传递 LangChain 标准 image 块。复用 convert_to_openai_messages 转成 image_url；图片 URL 原样交给已配置模型端点，不由 SDK 额外下载。
2. **工具续轮**：原生流输出保存标准 tool_calls，但输入转换只读取 additional_kwargs 中的原始调用。复用同一官方工具转换补齐所需元数据，保留函数名、参数、调用 ID 和结果配对；原生框架继续执行工具循环。
3. **部分用量**：原生转换对缺失字段补零。仅在缺少必要计数时保留 incomplete_provider_usage 原始记录并移除不完整的标准用量，完整用量显示不可用；不把未知量当零。完整三项计数仍用原生转换，不完整数据也不当作费用估算。

reasoning_effort 按用户声明传递，省略时不强行指定档位；有效值由具体模型决定。公开 reasoning/reasoning_content 及原生处理的公开思考内容继续使用 SDK 转换，不推测模型隐藏思考。模型窗口、输出上限、工具和 Schema 均使用既有冻结配置。

## API、验证与未覆盖范围

沿用 Provider 目录、Provider CRUD、Turn/Run、Context、消息和模型发现 Job。OpenAPI 保持 rc.52 的 **151 操作 / 113 路径 / 302 Schema**，没有新增公共字段、协议值或路径。目录状态/ETag 与版本锁、降级影响见[API 兼容性记录](../../reference/api/breaking-changes.md)。

本机实际安装 SDK，并通过真实 SDK 进程与模拟 HTTP 验证模型调用、工具循环、Schema、图片、思考、错误分类、用量、取消、目标保持和传输边界。共 106 个不同定向场景分批通过：13 个 NVIDIA 通用场景、13 个专项场景及 80 个 API/目录/环境/其他 SDK 相关场景。API、安装、构建和静态检查结果见[实施记录](../core-service/implementation.md)。模型列表 Job 通过模拟响应验证，不等于已验证真实账号的全部官方模型列表。

本阶段不支持旧 NVIDIA 专用 VLM/资产引用接口、NVCF 202 轮询、自动选择/迁移模型、Dynamo 或 GPU 推理服务安装。其他平台锁、真实托管账号和自建 NIM 端到端验证继续随 I07m/I26/I27 完成；其余 52 项 Provider 原生适配仍未完成。

## 框架证据

通过 docs-langchain MCP 核对 NVIDIA Provider 文档，通过 reference-langchain MCP 核对 ChatNVIDIA 接口；精确版本、_build_clients/finalizer、原生流和消息处理以下载的 1.4.3 wheel 源码及锁内摘要为准。

- [NVIDIA Provider 文档](https://docs.langchain.com/oss/python/integrations/providers/nvidia)。
- [ChatNVIDIA 原生 API](https://reference.langchain.com/python/langchain-nvidia-ai-endpoints/chat_models/ChatNVIDIA)。
- [langchain-nvidia-ai-endpoints 1.4.3](https://pypi.org/project/langchain-nvidia-ai-endpoints/1.4.3/)。

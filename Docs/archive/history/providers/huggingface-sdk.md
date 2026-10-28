---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Hugging Face 远端推理接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [SDK 安装](sdk-runtimes.md) · [当前能力](../../overview/current-capabilities.md#providers)

2026-09-15，I07m3n。ChatHuggingFace 使用原生 HuggingFaceEndpoint、InferenceClient/AsyncInferenceClient 和既有 openai_chat 入口；不要求核心环境安装这些依赖。

```powershell
zeekagent provider-runtime install chathuggingface --data-dir C:\path\to\service-data
```

Windows x64 / Python 3.12 完整锁含 42 个包，实际安装通过；固定 langchain-huggingface 1.2.2、huggingface-hub 1.31.0、langchain-core 1.6.3。依赖在安装时下载，没有安装 torch/transformers、下载模型权重或初始化本地 pipeline/tokenizer。可用 `--proxy-env ALL_PROXY` 显式指定现有代理。

默认根地址为 `https://router.huggingface.co/v1`，用户也可选择支持该原生请求格式的独立推理服务；模型名称始终来自冻结 Profile。默认地址来自 [Hugging Face 官方说明](https://huggingface.co/docs/inference-providers/en/index)。LangChain 接入由 docs-langchain MCP 与固定 wheel 源码核对；实例化只使用已知模型和端点，不请求 Hub 的默认模型或部署列表。

SDK 通过官方 HTTP client factory 创建受控客户端，生命周期由原生 SDK 管理，每个请求仍经过核心的目标/凭据检查。API key 在 SDK 中为非秘密占位值，真实值按派发时的引用解析。核心仅允许配置根地址下的聊天请求；模型列表复用既有兼容 /models 发现，实际端点未实现时会报错。

标准图片块通过 LangChain 原生消息转换投影，不改写历史，能力以实际模型声明为准。reasoning_effort 使用原生 SDK 的 extra_body 发送；未配置时不补默认值。原生 HF helper 把 JSON Schema 转为 `response_format={type:json_object,value:Schema}`，端点需支持这种格式；不将目录标注作为硬性能力限制。

原生 SDK 的 dataclass 字典视图会遗漏嵌套扩展字段，适配按实际对象保留公开 reasoning/reasoning_content；没有返回就不生成。实际 usage 严格保持完整/未知/重复/矛盾状态，分片并行工具仍由原生类转换。错误响应先有界读回，再交给 SDK 分类，避免 422 被响应未读取异常覆盖。

23 个不同新增参数/专项场景和 20 个目录回归，共 43 项分批通过：图片、强度、输出上限、工具续轮/并行分片、Schema、取消、撤销、HTTP 错误、公开思考、usage、版本锁、两种标准图片来源、HTTP Run/Context/模型发现。入口：[原生公共矩阵](../../../../CoreService/tests/integrations/test_common_sdk_models.py)、[图片与历史](../../../../CoreService/tests/integrations/test_huggingface_sdk.py)、[HTTP 对话](../../../../CoreService/tests/api/test_common_sdk_providers.py)。未做真实 HF 账号和其他平台实机验收。

本阶段目录为 55 available / 28 pending，42 SDK、13 项核心客户端、58 条目/协议组合，修订 2026-09-15.1；API 仍为 rc.54、151 操作/113 路径/304 Schema，无字段或数据库迁移。兼容性和能力历史同步更新，正式发布剩余仍暂估 12%–22%、7–12 开发人日（环境齐备）。

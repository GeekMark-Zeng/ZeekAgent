# 内置 Provider 与快速接入

基线：CoreService rc.52，2026-09-13。服务商是连接实例，内置接入类型是服务提供的 ProviderIntegration 目录，模型是实例内独立的 ModelProfile。

## 使用方式

1. 打开「设置 → 服务商与模型 → 内置服务商」，可按名称搜索，查看可用、待适配或全部接入。目录与修订号来自服务，不写死 19／64 的状态数量。
2. 对提供预设的接入点击「连接服务商」，填写 API Key，再点击连接。客户端已填入协议、建议地址和可编辑模型配置。需要 SDK 时按钮明确显示「连接并安装 SDK」。密钥只通过 Rust／Channel 交给 CoreService 加密，Provider 保存凭据引用。
3. 连接成功后进入已配置服务商，可以逐个编辑模型、思考强度、端点、备用模型和 embedding。对话输入区可直接选择新增模型；不会覆盖原有服务默认模型或其他 Provider。
4. 模型发现是显式后台 Job，不会自动发起计费连接测试。重新打开页面会读取发现缓存；未知能力仍需用户声明，不伪装成已经测试的配置。

「高级连接设置」保留名称、协议、地址、保存范围、环境引用和完整模型字段。地区不同的 Key 必须匹配对应端点，特别是 Qwen 等多地区服务。内置目录支持接入不代表当前账号拥有所有模型权限。

## 常用模型预设

以下是客户端提供的保守运行配置，`capability_source=declared`，不是服务端发现结果，也不是在线测试结论。用户点击连接时接受这些可查看／编辑的配置。上下文依据官方规格，输出上限是客户端默认单次额度，通常小于模型支持的最大值；不维护价格、不宣称始终使用最新模型。没有可靠依据的接入不会凭名称猜测模型或能力。

| 接入 | 预设模型 | 上下文窗口 | 输出额度 | 参数依据 |
|---|---|---:|---:|---|
| OpenAI | gpt-4.1-mini | 1,047,576 | 8,192 | [官方模型页](https://developers.openai.com/api/docs/models/gpt-4.1-mini) |
| Anthropic／ChatAnthropicTools 别名 | claude-sonnet-5 | 1,000,000 | 8,192 | [官方模型概览](https://platform.claude.com/docs/en/models/overview) |
| DeepSeek | deepseek-v4-flash、deepseek-v4-pro | 1,000,000 | 16,384 | [官方模型规格](https://api-docs.deepseek.com/quick_start/pricing/)；不再预设已停用的 chat／reasoner 旧名 |
| Gemini | gemini-2.5-flash | 1,048,576 | 16,384 | [官方模型页](https://ai.google.dev/gemini-api/docs/models/gemini-2.5-flash)；按共享窗口预留输出，输入额度保守低于官方输入上限 |
| Groq | llama-3.3-70b-versatile | 131,072 | 8,192 | [官方模型页](https://console.groq.com/docs/model/llama-3.3-70b-versatile) |
| OpenRouter | openai/gpt-4.1-mini | 1,047,576 | 8,192 | [平台模型页](https://openrouter.ai/openai/gpt-4.1-mini) |
| Qwen | qwen3.8-flash | 1,000,000 | 16,384 | [官方模型页](https://www.alibabacloud.com/help/en/model-studio/qwen3-8-flash)；此输出预留使输入预算不超过公开的 thinking 输入上限 |
| Moonshot | kimi-k2.5 | 262,144 | 8,192 | [官方模型卡和 API 示例](https://github.com/MoonshotAI/Kimi-K2.5) |

预设仅启用有依据的图片、工具与结构化输出能力。仅支持 JSON Object 不等于 JSON Schema，所以 DeepSeek／Groq 等预设没有把它当作严格结构化能力。思考档位留空，沿用 Provider 默认；可在模型编辑器声明支持档位并选择。

目前有 8 个常用接入类型加 1 个历史别名提供预设；剩余已适配类型仍可从目录建立连接，但模型、实例地址或环境条件可能需要补充。Ollama 默认无认证，需要已运行的服务和已下载模型；Studio 不下载模型权重。vLLM、Auxen、Snowflake 等可能要求用户自己的实例地址。QwQ 的能力存在地区差异，未用推测的工具能力生成一键预设。pending 类型只能查看，不能创建执行配置。

## SDK 安装

原生 SDK 目前包括 DeepSeek、Gemini、Ollama、Groq、OpenRouter、Qwen、QwQ、Moonshot。服务端只提供安装 CLI，没有公共安装 HTTP 端点，因此 Studio 使用独立本机命令：

```mermaid
sequenceDiagram
  participant UI as React
  participant Rust as Tauri Rust
  participant Installer as 随包安装入口
  participant Core as CoreService
  UI->>Rust: provider_runtime（Channel）
  Rust->>Installer: 指定内置 ID、动作及当前内置数据目录
  Installer->>Installer: 校验完整 wheel 哈希锁并安装／复用
  Installer-->>Rust: 环境引用、安装状态、包数量
  Rust-->>UI: Channel 结果
  UI->>Rust: createCredential / createProvider
  Rust->>Core: HTTP
  Core-->>UI: 经 Rust Channel 返回真实资源
```

- 仅允许八个受支持 ID 和 inspect／install，禁止前端指定 Python、脚本、锁文件、数据目录或明文 Key。安装入口复用未修改的 CoreService SDK 安装实现。
- 数据目录由 Rust 当前内置服务身份取得；外部服务模式不会向内置目录误装。外部服务请执行其 `zeekagent provider-runtime install <id> --data-dir <实际目录>`，再填写返回引用。
- SDK 首次连接先安装，再保存凭据及 Provider；失败或取消不会继续创建它们。重试复用完成的环境及已保存的凭据，不批量回滚可共享资源。
- Windows 启动器先建立拥有关系再启动 Python，取消、连接切换、窗口退出会停止安装进程树。未完成环境不标为可用；取消时已经完成的环境可留待重用。
- 安装代理仅接受环境变量名称，例如 `ALL_PROXY`；不把其值写入请求参数、日志或 Provider。默认不替用户选择安装代理。
- 「连接」页提供检查／安装 SDK，安装得到引用后仍需「保存连接」才修改 Provider。检查当前随包锁不会替换已配置的其他有效环境引用。
- 随包锁与运行时目前仅验收 Windows x64／Python 3.12。检查得到引用不等于安装完成；安装也不代表真实云账号、模型服务已验证。

客户端安装命令的响应通过原有 `BridgeEvent::Response/Error` 返回，不增设假 HTTP API，不直接从浏览器执行联网或进程。

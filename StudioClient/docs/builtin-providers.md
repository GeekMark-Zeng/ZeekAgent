# 内置 Provider 与快速接入

基线：CoreService rc.67，2026-09-16。服务商是连接实例，内置接入类型是服务提供的 ProviderIntegration 目录，模型是实例内独立的 ModelProfile。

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

当前目录包含 70 种 SDK 接入，69 种提供 Windows x64 锁，Apple 提供 macOS arm64 锁。客户端安装元数据从服务目录及实际锁生成，不再固定为早期 8 种。服务端只提供安装 CLI，没有公共安装 HTTP 端点，因此 Studio 使用独立本机命令：

```mermaid
sequenceDiagram
  participant UI as React
  participant Rust as Tauri Rust
  participant Installer as 随包安装入口
  participant Core as CoreService
  UI->>Rust: provider_runtime（Channel）
  Rust->>Installer: 指定内置 ID、动作及当前内置数据目录
  Installer->>Installer: 校验完整依赖及源码构建哈希锁并安装／复用
  Installer-->>Rust: 环境引用、安装状态、包数量、源码构建列表
  Rust-->>UI: Channel 结果
  UI->>Rust: createCredential / createProvider
  Rust->>Core: HTTP
  Core-->>UI: 经 Rust Channel 返回真实资源
```

- 仅允许随包元数据中有 SDK 锁的 ID 和 inspect／install，并在执行前检查平台；禁止前端指定 Python、脚本、锁文件、数据目录或明文 Key。安装入口复用未修改的 CoreService SDK 安装实现。
- 数据目录由 Rust 当前内置服务身份取得；外部服务模式不会向内置目录误装。外部服务请执行其 `zeekagent provider-runtime install <id> --data-dir <实际目录>`，再填写返回引用。
- SDK 首次连接先安装，再保存凭据及 Provider；失败或取消不会继续创建它们。重试复用完成的环境及已保存的凭据，不批量回滚可共享资源。
- Windows 启动器先建立拥有关系再启动 Python，取消、连接切换、窗口退出会停止安装进程树。未完成环境不标为可用；取消时已经完成的环境可留待重用。
- 安装代理仅接受环境变量名称，例如 `ALL_PROXY`；不把其值写入请求参数、日志或 Provider。默认不替用户选择安装代理。
- 「连接」页提供检查／安装 SDK，安装得到引用后仍需「保存连接」才修改 Provider。检查当前随包锁不会替换已配置的其他有效环境引用。
- 随包锁与运行时目前仅验收 Windows x64／Python 3.12。检查得到引用不等于安装完成；安装也不代表真实云账号、模型服务已验证。

客户端安装命令的响应通过原有 `BridgeEvent::Response/Error` 返回，不增设假 HTTP API，不直接从浏览器执行联网或进程。

## 云目标、身份与本机接入

普通托管 API 的 Key 流程保留。云部署、包装型 Provider、本机模型不能只凭一个 Key 确定运行目标；选择这些接入时会展开必需配置：

| 接入 | 必需配置及模型含义 |
|---|---|
| AzureChatOpenAI | 资源地址、API 日期版本；模型 ID 为部署名称 |
| Shroud／1claw | Agent ID、上游服务商；凭据为 Shroud Agent Key |
| Cloudflare | 32 位小写十六进制账户 ID |
| Abso | fast_model 和 slow_model 路由名称 |
| Vertex Gemini／Anthropic | 项目、区域、API 版本；单个 Publisher 模型 ID |
| Bedrock | 区域、可选基础模型提示；模型 ID 或推理配置 ARN |
| Watsonx | API 日期版本、项目或空间二选一；基础模型／部署模式，IAM Key／Bearer |
| OCI | compartment、方言、认证模式；profile 使用绝对配置文件路径；部署根不含 /predict |
| Kalibr | goal、tenant_id、1–8 条路由映射，引用已配置的 provider/model |
| SpendGuard | local://spendguard、底层模型引用、预算与外部 Sidecar 配置；不保存 Key |
| Apple | local://apple-foundation-models、system 模型、兼容 Mac SDK；不保存 Key，不支持 Windows 安装 |

身份来源按所选 Provider 展示：

| 模式 | Studio 中的凭据 | 服务主机前置条件 |
|---|---|---|
| Azure CLI | 无 | tenant_id；已登录 Azure CLI，可选配置路径 |
| Azure client secret | 客户端密钥 | tenant_id、client_id，可选 scope／authority |
| Azure managed identity | 无 | 可用托管身份，可选 client_id／scope |
| Google ADC | 无 | 已配置 ADC，可选绝对 config_path |
| Google service account | 完整 JSON | 有效服务账号密钥 |
| AWS profile | 无 | 已配置 profile 或默认身份，可选 config_path／credentials_path |
| AWS keys | JSON | access_key_id、secret_access_key、可选 session_token |
| Databricks profile | 无 | 已配置 profile，可选 config_path |
| Databricks OAuth | 客户端密钥 | client_id |

所有文件路径属于 **CoreService 所在主机**，必须为绝对路径或 `~/`；普通相对 OCI 路径在 rc.67 已被拒绝。Studio 不替用户登录云 CLI，不上传主机配置文件。密钥型认证沿用钥匙环／环境变量／已有引用；无密钥模式隐藏 API Key 并清空互斥凭据引用。

AzureChatOpenAI 选择云身份时会单独安装 Azure 身份 SDK，并写入 `cloud_identity.sdk_runtime_ref`。其他云接入可复用主 SDK；外部服务需先在服务主机安装，再填写引用。检查或安装 SDK 不代表账号已通过认证。

不支持模型发现的云部署／包装接入会禁用发现按钮并提示手工声明 Profile；Watsonx 基础模型和 Apple 本机发现仍保留。模型只填写总上下文窗口及最大输出额度，思考强度仍需符合所用 SDK 和实际模型支持的档位。

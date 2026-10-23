---
status: current
reviewed: 2026-10-18
---

# Provider 能力组合、SDK 升级与验证

## 范围与原故障

当前目录共 83 项接入：70 个隔离 SDK、3 个主服务直接 SDK、9 个协议接入和 1 个别名。`available` 表示适配代码可用，不能据此认定任意模型、账号或参数组合已经通过真实服务验证。

本轮故障发生在 DeepSeek 思考模式的意图识别阶段。旧策略把“支持工具调用”推断为“支持强制工具调用”，通过 ToolStrategy 生成 `tool_choice=required`，被远端拒绝。普通 OK 请求不能覆盖这个组合。SDK 版本也有滞后，升级 SDK 与修正能力策略需要分别验证。

## 执行时的统一策略

能力策略覆盖全部内置接入的已登记协议，也为自定义端点提供保守回退。它是本地确定性规则，不增加 Agent 或逐次网络探测。

1. 已声明且适配器支持的原生 JSON Schema，使用原生结构化输出；报告偏好不能覆盖服务商的强制工具选择限制。
2. 没有可用原生 Schema 时，使用已知兼容的 JSON 输出；未知组合使用普通文本承载 JSON，再进行完整的本地 Schema 校验。不会因为工具调用能力为真就强制工具调用，也不会为此关闭思考。
3. 模型明确拒绝 Schema 或格式参数且错误为已知的 400／422 时，可以切换到本地校验策略。认证、权限撤销、文件归属、未知效果和普通服务器错误不能被当成格式问题重试。
4. 一般格式修复最多两次，只允许模型输出修复，移除执行工具，保留原始输入、约束和已完成工具结果。真实工具调用按正常图执行，不在格式重试中执行或重放；原本没有执行工具的阶段不能透传意外调用，报告恢复仍由其既有恢复器处理。
5. 报告与摘要继续由各自已有恢复器管理次数和事实约束，避免多层重试相乘。未经验证的结果不能变成成功报告或权限授权。

轨迹会区分原生 Provider／工具格式与 `strategy=local`、`schema_validation=local` 的本地校验，不记录完整 Schema 或私有回复，也不把嵌套的普通摘要误标成外层报告合同。

新策略通过模型内部元数据传播，不扩展用户配置字段或数据库格式。当前仍为 current-8，不重置已有会话、凭据、操作日志和检查点。

结构化回复同时接受 JSON Schema 与原 Pydantic 业务校验，包含路径格式及字段间关系。业务校验失败也进入同一个有界格式修复，反馈字段位置；不将无效值自动放宽成授权。报告仍由原报告恢复器管理次数。

原生 SDK 同时使用执行工具与 JSON-object 报告时，JSON-object 是实际调用参数，不传入会将它误转换为函数 Schema 的 bind_tools。工具仍经过原生工具绑定，报告仍完整校验；真实 SDK 的工作者候选写入和报告续轮由完整图回归覆盖。

DeepSeek 的工具续轮还需要保存原 assistant 消息中的 `reasoning_content`。适配器保留实际存在的内容，未保存的推理不伪造为空白依据。

2026-10-24 的真实浏览器任务发现，固定 SDK 仍把工具消息的多模态数组整体序列化为字符串，导致图片 Base64 进入文本计数。`ManagedDeepSeek` 现在仅将 SDK 已转换、确有 `image_url` 的工具数组还原为原生内容块；普通文本、角色、调用 ID、实际推理和原始历史保持不变。两种图片表示均通过真实隔离 worker 的 HTTP 断言，连同现有回归共 20 项通过。[官方工具消息合同](https://api-docs.deepseek.com/api/create-chat-completion/)允许图片内容数组；[实测记录](../../verification/studio-client/browser-mcp-2026-10-24.md)单独记录运行中断与恢复结果。

## 服务商测试

显式测试不再只验证普通聊天。当前依次检查文本回复、声明的无副作用工具调用、携带原始消息和工具结果的后续回复，以及实际选用的结构化输出策略与本地校验。测试工具仅返回常量，没有文件、命令或外部系统副作用。

各请求用量累加，验证结果及诊断沿用现有持久 Job；同一幂等请求不会重新执行完整测试。模型派发继续受原有并发门禁、凭据和目标授权控制。测试取消或断连后的未知结果仍进入原有恢复边界。

正常任务的有效结构化回复仍只需要原来的一次模型请求；策略选择和 Schema 校验在本地完成，不增加专用 Agent 或每轮探测。只有格式错误才进入有界修复。显式服务商测试在声明支持工具时基础为四次模型请求，比原来的单次 OK 测试更充分；这项开销不加入普通任务的执行流程。

这些验证只证明被测端点、模型、SDK 引用、声明能力和当次参数。图片、未配置的思考强度及其他模型不能从一次成功外推。普通任务不会额外执行这些探测；用户配置、SDK 或服务版本变化后，应重新测试。

## 错误反馈

跨 SDK 进程只传递允许的错误分类、HTTP 状态、参数名及固定原因代码。兼容 OpenAI／Anthropic、Google、AWS、OCI 等 SDK 的状态和错误结构，支持识别工具选择、Schema 和参数不支持等情形，不导出异常原文、HTTP 正文／请求头、用户提示词或凭据。

父进程保留这些安全字段，避免只剩笼统的请求失败。显式隐藏的异常上下文不会被重新用来覆盖本地模型身份或权限拒绝，也不能因此误触发参数回退。客户端提供对应中文说明，详细字段沿用已有失败详情。

## 流式输出与执行收尾

部分 SDK 的 v3 工具块索引会在推理或正文之后重新从零计数。消息投影按每次模型请求的内容种类和原生索引分配独立持久块身份，保留原工具调用 ID、参数和事件身份。只有 `additional_kwargs.reasoning_content` 保存推理的原生工具回复，从真实字段补全公开输出，不编造或重复推理内容。

流式刷新失败仍会收敛模型尝试；先处理全部尝试，再独立封口各消息，避免单个输出错误遗留活动请求。清理或 Invocation 封口失败保留原始安全原因并要求核对记录，不绕过活动工具、未知效果或检查点守卫。本地索引转换不增加模型调用和额外持久化副本。

真实 SDK 的正文、工具、多工具和混合流经过完整 LangGraph v3 与持久化验证。准确故障链、152 项定向结果、真实 DeepSeek 探针和原任务恢复边界见[流式索引冲突修复记录](../../verification/core-service/sdk-stream-finalization-2026-10-18.md)。

## SDK 升级与冻结环境

SDK 桥接的默认 120 秒现在表示等待连接或 I/O 的无响应期限，不是整次推理的累计时限。owner 授权后的网络数据和模型片段会刷新等待期限；消费者保存片段的时间不占用等待计时。取消继续收束所属进程树，普通命令超时不变。无响应、断连、无效帧和 owner 权限拒绝分别保留真实分类及恢复边界，详见[执行链复核](../../verification/core-service/runtime-audit-2026-10-18.md)。

全部 70 份 SDK 锁已按本轮 PyPI 版本清单重新解析，保留完整依赖闭包和包 SHA-256；有新版的 15 个 SDK 根包已升级，其他根包维持上游最新版本并刷新兼容依赖。不能强迫仍依赖旧框架的 SDK 使用不兼容的新主版本。

主服务使用 LangChain 1.4.6、langchain-core 1.6.12、langchain-openai 1.7.2、langchain-anthropic 1.7.6、OpenAI 3.35.1、Anthropic 1.15.0；检查点框架保留 LangGraph 1.2.14、langgraph-checkpoint 4.2.0、SQLite saver 3.1.1；依赖锁与打包清单同步。

启动验证发现，连带升级 LangGraph／checkpoint／SQLite saver 会触发现有数据库保存的框架版本保护。因此最终依赖锁保留这三个原版本；它们满足新版 LangChain 的依赖要求。服务商 SDK 继续升级，不清库、不迁移检查点，也不放宽数据库框架版本校验。

涉及内部构造钩子的适配器仍检查完整的已审核版本组合。此前已审核的组合单独保存，避免更新默认版本后拒绝原检查点绑定的环境；不能把新旧依赖任意混搭。新锁安装到新运行时，旧环境和冻结配置不原地修改。Provider 端点、认证、启用状态、SDK 目标等变化继续执行原派发和恢复校验，不借升级放宽权限。

本轮将当前 DeepSeek 连接的默认 SDK 引用更新为新环境，已有 Run 的冻结配置不改写。原 Run 若继续，仍会检查当前 Provider／SDK 与冻结目标是否一致；目标变化会被拦截。需要先恢复其原 SDK 目标并通过安全检查，再继续原检查点，不能静默替换环境或重放已完成操作。旧 SDK 安装和检查点均保留。

Windows SDK 的新物理目录使用运行时摘要的短前缀，完整 68 字符运行时引用保持不变。已发布的旧长目录继续按原地址解析；完整 manifest 摘要、安装身份和路径检查防止冲突或目录重定向。此项解决原生 DLL 因路径过长而无法加载的问题。

Apple SDK 锁按 macOS 26 ARM64 解析；Windows 仍明确拒绝调用，不伪造设备支持。

## 当前 SDK 根包清单

| 接入 | 根包 | 本轮版本 | 锁目标 |
|---|---|---|---|
| `apertis` | `langchain-apertis` | 0.2.0 | win32 / AMD64 |
| `azureaichatcompletionsmodel` | `langchain-azure-ai` | 1.2.10 | win32 / AMD64 |
| `chatabso` | `langchain-abso` | 0.1.3 | win32 / AMD64 |
| `chatai21` | `langchain-ai21` | 1.2.0 | win32 / AMD64 |
| `chataimlapi` | `langchain-aimlapi` | 0.1.3 | win32 / AMD64 |
| `chatalephantai` | `langchain-alephantai` | 0.1.1 | win32 / AMD64 |
| `chatamazonnova` | `langchain-amazon-nova` | 1.0.1 | win32 / AMD64 |
| `chatanthropicvertex` | `langchain-google-vertexai` | 3.2.4 | win32 / AMD64 |
| `chatapplefoundationmodels` | `langchain-apple-foundation-models` | 0.2.0 | darwin / arm64 |
| `chatbaseten` | `langchain-baseten` | 0.2.5 | win32 / AMD64 |
| `chatbedrock` | `langchain-aws` | 1.9.0 | win32 / AMD64 |
| `chatbrainiall` | `langchain-brainiall` | 0.1.2 | win32 / AMD64 |
| `chatcerebras` | `langchain-cerebras` | 0.8.2 | win32 / AMD64 |
| `chatcloudflareworkersai` | `langchain-cloudflare` | 0.4.2 | win32 / AMD64 |
| `chatclovax` | `langchain-naver` | 0.1.1 | win32 / AMD64 |
| `chatcohere` | `langchain-cohere` | 0.6.0 | win32 / AMD64 |
| `chatcontextual` | `langchain-contextual` | 0.4.5 | win32 / AMD64 |
| `chatcrusoe` | `langchain-crusoe` | 0.2.2 | win32 / AMD64 |
| `chatdatabricks` | `databricks-langchain` | 0.21.0 | win32 / AMD64 |
| `chatdeepseek` | `langchain-deepseek` | 1.1.1 | win32 / AMD64 |
| `chatdiffbot` | `langchain-diffbot` | 0.2.0 | win32 / AMD64 |
| `chatdoubleword` | `langchain-doubleword` | 0.3.0 | win32 / AMD64 |
| `chatduel` | `langchain-duel` | 0.1.0 | win32 / AMD64 |
| `chatempiriolabs` | `langchain-empiriolabs` | 0.1.0 | win32 / AMD64 |
| `chatfeatherlessai` | `langchain-featherless-ai` | 0.1.2 | win32 / AMD64 |
| `chatfireworks` | `langchain-fireworks` | 1.7.1 | win32 / AMD64 |
| `chatgooglegenerativeai` | `langchain-google-genai` | 4.4.2 | win32 / AMD64 |
| `chatgradient` | `langchain-gradient` | 1.0.0 | win32 / AMD64 |
| `chatgreennode` | `langchain-greennode` | 0.0.1 | win32 / AMD64 |
| `chatgroq` | `langchain-groq` | 1.1.3 | win32 / AMD64 |
| `chathubris` | `langchain-hubris` | 0.1.1 | win32 / AMD64 |
| `chathuggingface` | `langchain-huggingface` | 1.2.3 | win32 / AMD64 |
| `chatinterfaze` | `interfaze-langchain` | 1.0.0 | win32 / AMD64 |
| `chatkalibr` | `langchain-kalibr` | 0.1.0 | win32 / AMD64 |
| `chatkinetica` | `langchain-kinetica` | 1.3.0 | win32 / AMD64 |
| `chatkserve` | `langchain-kserve` | 0.2.3 | win32 / AMD64 |
| `chatlitellm` | `langchain-litellm` | 0.11.1 | win32 / AMD64 |
| `chatmistralai` | `langchain-mistralai` | 1.1.6 | win32 / AMD64 |
| `chatmoonshot` | `langchain-moonshot` | 0.1.0 | win32 / AMD64 |
| `chatnebius` | `langchain-nebius` | 0.1.3 | win32 / AMD64 |
| `chatnetmind` | `langchain-netmind` | 0.1.0 | win32 / AMD64 |
| `chatneuralwatt` | `langchain-neuralwatt` | 0.1.0 | win32 / AMD64 |
| `chatnvidia` | `langchain-nvidia-ai-endpoints` | 1.5.0 | win32 / AMD64 |
| `chatocigenerativeai` | `langchain-oci` | 0.3.2 | win32 / AMD64 |
| `chatocimodeldeployment` | `langchain-oci` | 0.3.2 | win32 / AMD64 |
| `chatollama` | `langchain-ollama` | 1.1.0 | win32 / AMD64 |
| `chatopenrouter` | `langchain-openrouter` | 0.2.9 | win32 / AMD64 |
| `chatopenzoo` | `langchain-openzoo` | 0.1.0 | win32 / AMD64 |
| `chatparallel` | `langchain-parallel` | 0.5.0 | win32 / AMD64 |
| `chatperplexity` | `langchain-perplexity` | 1.4.1 | win32 / AMD64 |
| `chatpipeshift` | `langchain-pipeshift` | 0.1.1 | win32 / AMD64 |
| `chatpredictionguard` | `langchain-predictionguard` | 0.4.0 | win32 / AMD64 |
| `chatqwen` | `langchain-qwq` | 0.3.5 | win32 / AMD64 |
| `chatqwq` | `langchain-qwq` | 0.3.5 | win32 / AMD64 |
| `chatrunpod` | `langchain-runpod` | 0.2.0 | win32 / AMD64 |
| `chatsambanova` | `langchain-sambanova` | 1.1.1 | win32 / AMD64 |
| `chatsarvam` | `langchain-sarvamcloud` | 0.1.2 | win32 / AMD64 |
| `chatseekrflow` | `langchain-seekrflow` | 0.1.0 | win32 / AMD64 |
| `chattelnyx` | `langchain-telnyx` | 1.0.0 | win32 / AMD64 |
| `chatthalam` | `langchain-thalam` | 0.1.0 | win32 / AMD64 |
| `chattogether` | `langchain-together` | 0.4.0 | win32 / AMD64 |
| `chatupstage` | `langchain-upstage` | 0.7.7 | win32 / AMD64 |
| `chatvertexai` | `langchain-google-vertexai` | 3.2.4 | win32 / AMD64 |
| `chatwatsonx` | `langchain-ibm` | 1.1.2 | win32 / AMD64 |
| `chatwriter` | `langchain-writer` | 0.3.5 | win32 / AMD64 |
| `chatxai` | `langchain-xai` | 1.3.0 | win32 / AMD64 |
| `chatxinference` | `langchain-xinference` | 0.1.2 | win32 / AMD64 |
| `chatyutorinavigator` | `langchain-yutori` | 0.2.0 | win32 / AMD64 |
| `modelscopechatendpoint` | `langchain-modelscope-integration` | 0.1.1 | win32 / AMD64 |
| `spendguardchatmodel` | `spendguard-sdk` | 0.6.1 | win32 / AMD64 |

## 实现与验证入口

- [能力策略](../../../CoreService/src/integrations/model_capabilities.py)
- [结构化策略](../../../CoreService/src/runtime/structured_output.py)及[本地 JSON 校验](../../../CoreService/src/runtime/validated_json.py)
- [SDK 错误字段](../../../CoreService/src/integrations/sdk_error_details.py)
- [服务商能力测试](../../../CoreService/src/application/provider_capability_probe.py)
- [SDK 锁更新工具](../../../CoreService/tools/refresh_sdk_locks.py)
- [旧审核版本组合](../../../CoreService/src/data/sdk-recovery-versions.json)
- [全部内置策略回归](../../../CoreService/tests/runtime/test_provider_capability_combinations.py)
- [真实 SDK 边界回归](../../../CoreService/tests/integrations/test_native_capability_combinations.py)
- [冻结 SDK 版本恢复](../../../CoreService/tests/integrations/test_sdk_recovery_locks.py)
- [安全错误解析](../../../CoreService/tests/integrations/test_safe_provider_errors.py)

本地真实 SDK 加模拟 HTTP 用来验证编码、流式、续轮、取消、授权和错误边界，不能冒充所有供应商真实账号验收。实际服务验收单独记录在[Provider 验收矩阵](../../verification/provider-acceptance.md)。

## 真实服务与启动验收

2026-10-18，正常客户端使用默认 current-8 目录启动，健康接口 `ok`、存储 `ready`、无诊断。保留原框架版本后，原数据库通过只读预检；无需清库或修改版本保护。

当前 `api.deepseek.com` 的 `deepseek-v4-flash` 已用 langchain-deepseek 1.1.1、新 SDK 引用 `sdk_5c208e3f8a003b6ca60dc2da441ab3c6c23ca8960bdf2dfd36c478867328710e` 验证：

- 原配置默认思考强度：正式 Provider Test Job 通过文本、工具调用及原始消息续轮、JSON 输出和本地 Schema 校验；实际用量 657 Token。
- 原任务使用的 `high` 思考强度：通过正式模型解析、会话强度覆盖、目标授权和凭据管道进行同一组检查；数据库设为只读，全部通过，实际用量 656 Token。没有修改保存的默认强度。

两次检查均不执行项目工具、不续跑原失败任务。不能外推为 V4 Pro、图片、其他账号／端点或全部强度档位通过。其余真实服务验收保持待执行。

## 回归结果与兼容性修复

一次全量执行 4,931 项：4,840 通过、83 失败、8 项环境跳过。未重复执行全量；失败项按根因修复并定向复验，补充新增回归后重新收集当前 4,977 项名称，逐项合并结果为 **4,969 通过、8 跳过、0 剩余失败、0 遗漏**。原始日志、JUnit 和逐项对账位于 `.dev/studio-client/{logs,reports}/provider-upgrade-20261018/`；人工单项 CLI 结果与 XML 结果分别记录，不把未执行写成通过。

全量首次包含连带升级的框架组件；最终固定回原检查点框架后，单独复验框架契约、检查点保留、原失败项及受影响的能力／错误边界。最终组合的 109 项能力、原生 SDK 错误和框架契约回归通过。没有通过清库或放宽检查点版本守卫消除失败。

主要修复及复核：

- Cloudflare 0.4.2 增加流式回调关键字参数，适配器接受新签名，继续保留原用量、工具片段、显式模型和参数。
- Anthropic Vertex 新依赖要求 HTTPX2 客户端；按原生客户端构造签名选择受控传输类型，保留区域、项目、令牌及取消检查。
- NVIDIA 1.5.0 会给明确的代理前缀追加 `/v1`；恢复用户声明的完整基础地址，由 owner 继续校验最终请求目标，并关闭新版的可选用量遥测。
- LiteLLM 的延迟流式异常继续保留显式模型身份拒绝；不允许 SDK 路由前缀改写目标，也不让已隐藏的 SDK 500 覆盖本地拒绝。
- 补齐本地 JSON 的输出合同观测。测试按真实选择的 JSON／工具格式响应；不再假定普通工具能力必然要求强制报告工具。
- 新 SDK 不再把本地权限／凭据拒绝包装成连接异常；测试断言真实拒绝原因、无额外 HTTP 和无自动重试。
- 校正过期夹具中的通用主 Agent 定义、命名验证项及必要的项目整体审查预期，保留只读权限、文件归属、模块并行和完整验证要求；没有为了测试通过删除产品验证。
- `Run.reason` 补齐已有的非空序列化 Schema 标注，保持公开契约及实际省略空值的行为一致。

严格 mypy 全服务检查 701 个模块，发现一处新增适配器类型问题并单独修复复验；最终 11 个受影响模块检查通过。受影响文件 Ruff、客户端类型／语言／契约、TypeScript／Vite／Tauri debug 构建通过。客户端只有文案变化，未重复执行整套交互与 Rust 测试。

8 项跳过为 4 项未配置不可变 Linux 测试镜像的真实容器场景，以及 4 项宿主缺少符号链接权限的场景。Apple Foundation Models 仅完成适用平台锁解析；Windows 不执行其设备推理，不能冒充 macOS 实机验收。

最终客户端已重新构建并从正常入口启动，窗口响应正常，健康接口 `ok`、存储 `ready`、无诊断。实际打包目录的 685 个 Python 模块和 77 个 JSON 资源均与源码一致，受影响的 Sidecar 一致性测试通过；没有增加 profile 或临时启动脚本。

真实测试及最终重启后的原运行版本、执行代次、3 个检查点和 21 条写入记录摘要一致，SQLite quick_check 为 `ok`、外键错误为零，仍为 current-8；没有自动续跑或重做原任务。仅当前 Provider 的默认 SDK 引用按版本化 API 切换到新安装，原冻结 SDK 与检查点不改写；继续旧任务仍须满足前述目标校验。

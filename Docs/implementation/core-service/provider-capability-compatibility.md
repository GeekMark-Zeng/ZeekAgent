---
status: current
reviewed: 2026-12-16
---

# Provider 能力组合、SDK 升级与验证

## 范围与能力边界

当前目录共 83 项接入，均有独立 SDK 安装入口；原核心协议连接仍可保留无 SDK 引用的已冻结定义。`available` 表示适配代码可用，不能据此认定任意模型、账号或参数组合已经通过真实服务验证。

Windows 桌面发行包为其中 15 项常见接入附带去重 wheel 资源与完整哈希锁，首次使用在本地初始化，其余接入按需下载。全部已安装环境保持不可变引用，显式升级仍解析当前兼容版本。离线安装／导入通过只证明环境完整性，不等于所有账号和模型组合已做真实推理验收。

工具调用能力不能直接推导强制工具选择、推理与 Schema 可任意组合。能力策略和 SDK 兼容分别校验；普通文本成功不能覆盖带工具或结构化结果的实际组合。

## 执行时的统一策略

能力策略覆盖全部内置接入的已登记协议，也为自定义端点提供保守回退。它是本地确定性规则，不增加 Agent 或逐次网络探测。

1. 已声明且适配器支持的原生 JSON Schema，使用原生结构化输出；报告偏好不能覆盖服务商的强制工具选择限制。
2. 没有可用原生 Schema 时，任务报告若支持普通工具调用，提供专用报告函数并使用 `tool_choice=auto`，由原报告中间件消费返回数据，不把报告函数派发为业务工具；不发送强制工具选择或 JSON-object 参数。普通结构化阶段及不支持工具的模型继续使用已知兼容的 JSON 输出，未知组合使用普通文本承载 JSON，再进行完整本地校验。不会为此关闭思考。
3. 模型明确拒绝 Schema 或格式参数且错误为已知的 400／422 时，可以切换到本地校验策略。认证、权限撤销、文件归属、未知效果和普通服务器错误不能被当成格式问题重试。
4. 一般格式修复最多两次，只允许模型输出修复，移除执行工具，保留原始输入、约束和已完成工具结果。真实工具调用按正常图执行，不在格式重试中执行或重放；原本没有执行工具的阶段不能透传意外调用，报告恢复仍由其既有恢复器处理。
5. 报告与摘要继续由各自已有恢复器管理次数和事实约束，避免多层重试相乘。未经验证的结果不能变成成功报告或权限授权。

轨迹会区分原生 Provider／工具格式与 `strategy=local`、`schema_validation=local` 的本地校验，不记录完整 Schema 或私有回复，也不把嵌套的普通摘要误标成外层报告合同。

能力策略通过内部元数据传播，实际请求继续接受凭据、能力和恢复校验，不通过格式策略扩大工具权限。

结构化回复同时接受 JSON Schema 与原 Pydantic 业务校验，包含路径格式及字段间关系。业务校验失败也进入同一个有界格式修复，反馈字段位置；不将无效值自动放宽成授权。报告仍由原报告恢复器管理次数。

自动选择的报告函数只解决输出形状，校验仍使用原报告 Schema、事实锚点和回执准入。模型仍可先调用已准入的业务工具，准备好后提交一次报告；格式恢复期间仅保留报告数据通道，业务工具继续移除。原始结果未给出可校验结论时，格式恢复仍不能补造成通过。策略不增加模型请求，原生 Provider Schema 和已兼容的强制工具策略继续沿用原路径。

原生 SDK 同时使用执行工具与 JSON-object 报告时，JSON-object 是实际调用参数，不传入会将它误转换为函数 Schema 的 bind_tools。工具仍经过原生工具绑定，报告仍完整校验；真实 SDK 的工作者候选写入和报告续轮由完整图回归覆盖。

DeepSeek 的工具续轮还需要保存原 assistant 消息中的 `reasoning_content`。适配器保留实际存在的内容，未保存的推理不伪造为空白依据。

`ManagedDeepSeek` 将 SDK 已转换且确有 `image_url` 的工具数组还原为原生内容块，避免图片 Base64 被当成纯文本；普通文本、角色、调用 ID、真实推理和原始历史保持不变。对应 HTTP 边界测试与实际图恢复分开验证。

## 服务商测试

显式测试不再只验证普通聊天。当前依次检查文本回复、声明的无副作用工具调用、携带原始消息和工具结果的后续回复，以及实际选用的结构化输出策略与本地校验。测试工具仅返回常量，没有文件、命令或外部系统副作用。

各请求用量累加，验证结果及诊断沿用现有持久 Job；同一幂等请求不会重新执行完整测试。模型派发继续受原有并发门禁、凭据和目标授权控制。测试取消或断连后的未知结果仍进入原有恢复边界。

正常任务的有效结构化回复仍只需要原来的一次模型请求；策略选择和 Schema 校验在本地完成，不增加专用 Agent 或每轮探测。只有格式错误才进入有界修复。显式服务商测试在声明支持工具时基础为四次模型请求，比原来的单次 OK 测试更充分；这项开销不加入普通任务的执行流程。

这些验证只证明被测端点、模型、SDK 引用、声明能力和当次参数。图片、未配置的思考强度及其他模型不能从一次成功外推。普通任务不会额外执行这些探测；用户配置、SDK 或服务版本变化后，应重新测试。

## 错误反馈

跨 SDK 进程只传递允许的错误分类、HTTP 状态、参数名及固定原因代码。兼容 OpenAI／Anthropic、Google、AWS、OCI 等 SDK 的状态和错误结构，支持识别工具选择、Schema 和参数不支持等情形，不导出异常原文、HTTP 正文／请求头、用户提示词或凭据。

父进程保留这些安全字段，避免只剩笼统的请求失败。显式隐藏的异常上下文不会被重新用来覆盖本地模型身份或权限拒绝，也不能因此误触发参数回退。客户端提供对应中文说明，详细字段沿用已有失败详情。

## 流式输出与执行收尾

部分 SDK 的工具块索引会在推理或正文之后重新从零计数。消息投影按每次模型请求的内容种类和原生索引分配独立持久块身份，保留原工具调用 ID、参数和事件身份。只有 `additional_kwargs.reasoning_content` 保存推理的原生工具回复，从真实字段补全公开输出，不编造或重复推理内容。

流式刷新失败仍会收敛模型尝试；先处理全部尝试，再独立封口各消息，避免单个输出错误遗留活动请求。清理或 Invocation 封口失败保留原始安全原因并要求核对记录，不绕过活动工具、未知效果或检查点守卫。本地索引转换不增加模型调用和额外持久化副本。

早期版本曾用 LangGraph v3 核对真实 SDK 的正文、工具、多工具和混合流。准确故障链、152 项定向结果、真实 DeepSeek 探针和原任务恢复边界见[流式索引冲突修复记录](../../archive/verification/core-service/sdk-stream-finalization-2026-10-18.md)。

## SDK 升级与冻结环境

SDK 桥接的默认 120 秒现在表示等待连接或 I/O 的无响应期限，不是整次推理的累计时限。owner 授权后的网络数据和模型片段会刷新等待期限；消费者保存片段的时间不占用等待计时。取消继续收束所属进程树，普通命令超时不变。无响应、断连、无效帧和 owner 权限拒绝分别保留真实分类及恢复边界，详见[执行链复核](../../archive/verification/core-service/runtime-audit-2026-10-18.md)。

SDK 按显式下载时的当前兼容版本生成完整平台锁与包 SHA-256；手动升级在独立新环境安装，再验证实际协议组合。不为追求新版本强迫依赖旧框架的 SDK 使用不兼容主版本，也不把锁定版本称为上游实时最新版本。

核心和检查点框架版本以 `pyproject.toml`、`uv.lock` 为准，SDK worker 版本以对应运行时锁为准。第三方清单与分发要求见[版本来源](../../design/architecture/technical-stack.md)和[依赖说明](../../reference/third-party.md)。

数据库记录检查点框架身份，依赖升级必须先核对兼容性；不能为了启动而修改版本保护、清空检查点或偷偷切换已冻结 SDK。需要不同数据格式时按明确维护方案处理，不能用 SDK 安装当作数据库升级流程。

涉及内部构造钩子的适配器仍检查完整的已审核版本组合。此前已审核的组合单独保存，避免更新默认版本后拒绝原检查点绑定的环境；不能把新旧依赖任意混搭。新锁安装到新运行时，旧环境和冻结配置不原地修改。Provider 端点、认证、启用状态、SDK 目标等变化继续执行原派发和恢复校验，不借升级放宽权限。

已保存 Provider 的默认 SDK 引用只有通过显式版本化配置修改才改变。活动和历史 Run 保留原冻结环境，不能将默认值更新冒充旧运行已经升级或重新验证。

Windows SDK 的新物理目录使用运行时摘要的短前缀，完整 68 字符运行时引用保持不变。已发布的旧长目录继续按原地址解析；完整 manifest 摘要、安装身份和路径检查防止冲突或目录重定向。此项解决原生 DLL 因路径过长而无法加载的问题。

Apple SDK 锁按 macOS 26 ARM64 解析；Windows 仍明确拒绝调用，不伪造设备支持。

## SDK 版本来源

当前目录与根包版本由 `src/data/provider_integrations.json`、`sdk-runtime-locks/` 和安装清单维护，不能从一台旧机器的安装表推导当前版本。升级需要验证实际适配，旧运行继续使用冻结环境，不自动重绑定到新 SDK。

## 2026-12-13 运行时升级

每次调用按继承的检查点命名空间定位自己的根图。流式工具参数在执行前用原始片段核实 JSON 对象完整性，不能将预览阶段自动补齐的内容当作可执行写入。对于多条并行工具调用，保留错误调用的原始参数供历史恢复，同批的有效操作按原流程授权。OpenAI Responses 的工具声明保留原有 `strict` 语义。识别 HTTP 400 的 `context_length_exceeded` 时走上下文处理流程，不把相同请求作为网络错误重试。直接连接和独立 SDK 都有请求级回归。

按[上游迁移说明](https://docs.langchain.com/oss/python/migrate/event-streaming)切换到 `astream(version="v2")`。只取根图的最终值与中断信息。原生模型回调以 `run_id` 关联已登记请求，分段写入正文、公开推理摘要和工具参数。工具参数只消费 `tool_call_chunks` 一份。最终输出仍受工作流交付阶段约束。连接失败沿原异常路径进入回执核对，不能伪装成远端工具已执行的结果。

## Qwen 与 QwQ 的独立环境

新安装的 `chatqwen` 和 `chatqwq` 使用[阿里云 OpenAI 兼容接口](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope)。两份 Windows 锁复用受审的 `langchain-openai` 轮包，分别绑定自己的接入标识、地址与环境引用。运行时只允许 Chat Completions，通过宿主代理 HTTP，保留 DashScope 的输出参数、流式工具调用、用量与公开摘要。旧模型对两种[长度参数](https://help.aliyun.com/zh/model-studio/api-compatibility-upgrade-notice)的解释可能不同，切换 SDK 不改变原来的 `max_tokens` 语义。

[宿主接入表](../../../CoreService/src/data/core-sdk-routes.json)由服务和 Studio 合同生成器共同读取。只有表内的接入允许不指定独立环境。两个接入使用同一个 Python 包不能据此推断环境可互换。安装探针、执行、元数据读取和重建都从已核对标识、平台与摘要的计划选择适配器。清单不能提供任意模块路径。

本次 Windows 随包的 15 份锁均不含 `orjson` 或 `json-repair`。已有 [langchain-qwq 0.4.0](https://pypi.org/pypi/langchain-qwq/0.4.0/json) 冻结环境包含两代适配所用的包，优先识别原根包，继续使用原类和原引用。它们仍受 [orjson 公告](https://osv.dev/vulnerability/PYSEC-2026-4404)影响。旧环境缺失时须提供匹配的锁和轮包，不能把新环境冒充旧环境。详见[隔离安装和回归记录](../../archive/verification/shared/sdk-routes-2026-12-16.md)。

## 实现与验证入口

- [能力策略](../../../CoreService/src/modules/capabilities/models/internal/integrations/model_capabilities.py)
- [结构化策略](../../../CoreService/src/modules/execution/internal/runtime/structured_output.py)及[本地 JSON 校验](../../../CoreService/src/modules/execution/internal/runtime/validated_json.py)
- [SDK 错误字段](../../../CoreService/src/modules/capabilities/models/internal/integrations/sdk_error_details.py)
- [服务商能力测试](../../../CoreService/src/modules/execution/internal/application/provider_capability_probe.py)
- [SDK 锁更新工具](../../../CoreService/tools/refresh_sdk_locks.py)
- [旧审核版本组合](../../../CoreService/src/data/sdk-recovery-versions.json)
- [全部内置策略回归](../../../CoreService/tests/runtime/test_provider_capability_combinations.py)
- [真实 SDK 边界回归](../../../CoreService/tests/integrations/test_native_capability_combinations.py)
- [冻结 SDK 版本恢复](../../../CoreService/tests/integrations/test_sdk_recovery_locks.py)
- [安全错误解析](../../../CoreService/tests/integrations/test_safe_provider_errors.py)

本地真实 SDK 加模拟 HTTP 用来验证编码、流式、续轮、取消、授权和错误边界，不能冒充所有供应商真实账号验收。[历史 Provider 验收矩阵](../../archive/verification/provider-acceptance.md)仅对应其记录的端点和日期，当前服务按下述方法重新验证。

当前验收方法见[Provider 验收](../../verification/provider-acceptance.md)。安装、模拟协议、真实 SDK 边界和真实账号测试分别记录，未验证组合不能标为通过。

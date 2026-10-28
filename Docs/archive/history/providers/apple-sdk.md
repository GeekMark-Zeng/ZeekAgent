---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Apple 本机模型接入

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回索引](../../legacy-documentation-home.md) · [能力清单](../../overview/current-capabilities.md) · [用户验收](../../verification/core-service/user-acceptance.md)

2026-09-16，I07m3ak。目录中的 ChatAppleFoundationModels 使用 langchain-apple-foundation-models 0.2.0 和 apple-foundation-models 0.2.2；35 包 macOS arm64/Python 3.12 完整 wheel 哈希锁已解析。当前 Windows 环境不能运行 Apple 原生框架，原生安装、模型生成和取消回收必须在受支持 Mac 上验收。

配置 integration_id=chatapplefoundationmodels、protocol=apple_foundation、base_url=local://apple-foundation-models，Profile.name 固定为 system，设置已安装的 sdk_runtime_ref。无需且不接受凭据引用。它不调用 HTTP 模型服务；local URI 表达本机模型身份。需要 macOS 26+、Apple Silicon、已开启 Apple Intelligence 且系统模型已下载。

现成 LangChain 封装仅消费最后一条用户消息，并把工具回调交给 Apple 进程直接执行，不能直接满足本服务的历史恢复与审批规则。适配层每次新建并关闭原生 Session：系统指令传入 instructions，完整有效对话（含助手工具请求与真实结果）作为明确的 JSON 历史传入。不会遗失之前的对话或凭空补充结果。

工具使用原生受约束 JSON 生成选择一个工具及参数，返回标准 LangChain tool_call，随后由核心的既有工具执行/审批流程处理。没有向 Apple Session 注册可执行 Python 回调；工具实际结果在下一次调用的历史中返回。工具名、参数必须满足服务工具契约，未知工具或非法选择失败。此处是工具选择桥接，不宣称调用了 Apple 的自动工具回调机制。无工具时用户 JSON Schema 直接交给原生生成；同时使用工具和结构化输出时，工具选择仍受约束，最终业务 JSON 由上层 LangChain 结构化结果校验。

当前绑定的 Session.generate 只接受文本，没有图片和 reasoning_effort 参数；实际传入这些内容会明确返回 model_capability_unsupported。这来自固定绑定的真实接口限制，不来自目录能力表。完整响应通过 SSE 交付，不伪造逐 token 流、思考或用量；用量保持未知。完整历史的 JSON 编码有额外 token 开销，选择上下文上限时应为其留余量，原生窗口错误不会被当作成功。

服务使用独立进程隔离框架的全局 Session 状态；原生 Session 正常结束时关闭，超时/取消时沿用已有进程树回收。显式模型发现仅检查本机可用性并返回 system，不调用模型生成。Windows/Linux 以及不支持的硬件不会尝试下载或启动该模型。

当前已完成 36 项测试：9 项使用 Session 测试替身的完整历史、工具回合、非法选择、Schema 和资源关闭测试，5 项 API/平台诊断，22 项目录契约回归。ruff/mypy 通过。这些结果不代替 Mac 原生验收。

API rc.65 新增 apple_foundation 枚举与 local://apple-foundation-models URI；151 操作、113 路径、310 Schema 不变。仅接受 HTTP(S) 的客户端端点校验器需要更新；旧远程 Provider 行为保持不变。见[API 变更](../../reference/api/breaking-changes.md)。

## Mac 验收步骤

1. 准备 Apple Silicon Mac、macOS 26+、Python 3.12，开启 Apple Intelligence 并等待系统模型下载完毕。
2. 安装当前 CoreService 构建，在终端执行 `zeekagent provider-runtime install chatapplefoundationmodels --data-dir <测试数据目录>`。应输出 sdk_runtime_ref；保留安装日志，不在 Windows/Linux 执行此项。
3. 启动测试服务，按上述配置创建 Provider。显式发现应仅返回 system；关闭 Apple Intelligence 后，测试/发现必须失败并保留可见诊断。
4. 连续两轮对话，第一轮给出随机标记，第二轮询问；检查历史完整传入。随后执行只读文件工具任务，确认有标准工具调用/结果，审批与权限规则照常生效。
5. 选择 JSON Schema 输出，验证字段及类型；对非法工具、模型窗口超限、取消和服务重启检查失败/恢复行为，确认没有遗留 worker。
6. 尝试图片输入或 reasoning_effort，预期明确 422，不静默忽略；检查用量为未知，没有假 token 计数。

记录设备/系统/Python、构建提交、SDK 引用、实际模型可用性和每步结果；失败仍是发布验收缺口，不勾选为已通过。

依据固定包源码、[绑定项目](https://github.com/btucker/apple-foundation-models-py)和 [LangChain BaseChatModel 契约](https://reference.langchain.com/python/langchain-core/langchain_core/language_models/chat_models/BaseChatModel)。

---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# OpenAPI 文档验证记录

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../../START_HERE.md).


2026-09-20 rc.75：会话reasoning_effort、首轮输入、PATCH空值语义及工作区导出Schema同步。154操作/114路径/316模型不变，模块化YAML与分发JSON一致，两个入口均通过openapi-spec-validator。首轮/PATCH实际响应、导出数据按发布Schema验证通过；64项服务端定向结果见[实施记录](../../../history/core-service/implementation.md)。

2026-09-20 rc.73：WorkingCopy新增storage_mode，直接工作区与分叉/应用语义更新；154操作、114路径、316Schema。模块化YAML/JSON一致性通过，单文件标准校验通过。workspace-bundle发布Schema补齐已有生命周期字段，真实编辑审批导出包验证通过。详细回归结果见[实施记录](../../../history/core-service/implementation.md)。

2026-09-19 rc.72：意图输出额度改为可空正整数，默认null继承模型配置；公开设置API验证16000/null往返及设计Schema通过，模块化YAML/分发JSON一致性通过。仍为154操作/114路径/316Schema，无数据库迁移；路由与预算回归见[实施记录](../../../history/core-service/implementation.md)。

2026-09-19 意图预算修复：API rc.71，154 操作/114 路径/316 Schema 不变；`PipelineSettings.intent_max_output_tokens` 默认值同步为 4096，64–4096 范围保留。模块化 YAML/分发 JSON 一致性测试 1 项通过，`openapi_spec_validator` 校验单文件 JSON 通过；运行时与设计 Schema 的预算属性逐项相同。显式配置和历史 Run 冻结值保留，无数据库迁移。运行行为回归及打包结果见[实施记录](../../../history/core-service/implementation.md)。

2026-09-19 RLC：API rc.70，154 操作/114 路径/316 Schema。工作区/会话 DELETE、归档和维护列表、session_delete 结果已同步；模块化 YAML 与紧凑单文件 JSON 一致，OpenAPI 和全部 Schema 验证通过，运行时方法/路径/operationId 完全对齐。134 项不同定向测试通过（包含新增生命周期与原生检查点清理），ruff/mypy 通过；4,922 个本地文档路径有效。未运行全量套件，未操作真实用户数据；兼容性与升级边界见[变更记录](../breaking-changes.md)。

2026-09-18 ST：API rc.68，151 操作/113 路径/314 Schema。首条消息创建替换旧空会话请求；设计与运行时 OpenAPI 均通过规范校验，314 个 Schema 合法，两个新请求/响应示例通过验证。模块化 YAML 与 468 行 JSON 等价；本次完整测试结果见[实施记录](../../../history/core-service/implementation.md)。

2026-09-16 发布收尾：2026-09-16 RLS02–RLS04 收尾：固定清单 3,442 项全部执行，合并结果 3,434 通过、8 项环境跳过；另新增 OpenAPI YAML/JSON 契约测试 1 项通过，共 3,435 个不同场景通过。无未执行项、无重复计数的基线场景、无未解决失败。组合执行的一项 5 秒等待超时已单独复核通过；首次失败和复核都保留，不写成一次零失败运行。 设计仍为 rc.67；YAML/JSON 语义一致、全部 Schema 与运行时调用契约通过。本次 API 没有进一步变更。

2026-09-16：rc.67 为 151 操作/113 路径/313 Schema。发现并修复 Provider 选项拆分后两个 YAML 引用仍指向旧文件；新增测试先复现失败后通过，YAML 展开与 JSON 相同。313 个 Schema/JSON 规范检查通过；当前模型文档章节完整，本地链接/锚点 5,411 项通过。完整固定清单回归结果随后写入发布记录。

2026-09-15 I07h2/I07m3t 收尾：设计 API rc.56、151 操作/113 路径/305 Schema，两份规范和全部 Schema 校验通过，模块化 YAML 与 JSON 一致；运行时操作/类型盘点通过。三阶段分别验证 100、33、65 个不同场景（阶段之间含关联回归重叠），原生流错误修复先复现 5 个失败后定向通过。5,050 个本地文档链接/锚点、48 份 SDK 锁及 560 项 wheel 源码/数据已核对，既有历史与 122 项需求 ID 保留；尚未完成实际账号及跨平台终验。

2026-09-15 I07m2e：API rc.56 新增 CloudflareOptions/ProviderDefinition.cloudflare，151 操作/113 路径不变，305 Schema；模块化 YAML 与 JSON 展开一致，两份规范和全部 Schema 通过校验。46 个新增场景及 54 项既有回归共 100 项通过，旧序列化、账号激活/冻结与原生 HTTP Run 已验证；真实账号及跨平台终验仍待完成。

2026-09-15 I07m3q–I07m3s：同步传输、AI21/Pipeshift 原生接入保持 API rc.55，无机器 Schema 变动；两份规范及全部 304 Schema 校验通过，模块化 YAML 展开与 JSON 一致。151 操作/113 路径盘点及共享类型回归通过；4,986 个文档本地链接/锚点和 122 项需求 ID 核对，原能力历史保留。完整构建及各阶段测试范围见最新实施记录；不作为真实账号或其他平台终验。

2026-09-15 I07m3p：设计 API rc.55，新增 cohere_chat 协议枚举，151 操作/113 路径/304 Schema 不变。模块化 YAML 展开与 JSON 完全一致，两份规范及全部 Schema 校验通过，运行时操作盘点一致。40 个不同新增场景与 65 个已有协议/Provider/API 场景，共 105 项分批通过；真实账号/其他平台未验收。严格枚举迁移见[兼容性记录](../breaking-changes.md)。

2026-09-14 I07m2d：设计 API rc.54，151 操作/113 路径/304 Schema，新增 ShroudOptions 及 ProviderDefinition.shroud 条件配置；两份规范和全部 Schema 通过校验，方法/路径/operationId 与运行时一致，其余路径和模型保持原内容。65 个不同定向场景通过，旧配置序列化兼容；4793 个本地文档链接/锚点有效，能力页先前历史保留。严格客户端升级要求见[兼容性记录](../breaking-changes.md)。

2026-09-14 I07m2c：设计 API 升至 rc.53，151 操作/113 路径/303 Schema；新增 AzureOpenAIOptions，ProviderDefinition 新增可选 azure_openai 与条件约束，其他 Schema 和全部路径保持原内容。模块化 YAML 与单文件 JSON 语义一致，两份规范及全部 Schema 校验通过；运行时操作盘点一致。119 个不同定向场景分批通过，旧序列化/摘要兼容、Azure 路由/认证/激活及实际 HTTP 对话已验证；严格客户端新字段与回滚影响见[兼容性记录](../breaking-changes.md)。4739 个本地文档路径/锚点有效，当前 Provider 表与随包目录一致，既有能力变更历史原样保留。真实 Azure 账号及其他平台仍待验收。

2026-09-14 I07m3d：新增四个 SDK 接入及 Perplexity 显式 Chat/Responses 路线，使用既有字段和协议枚举，机器规范没有结构变化，仍为 rc.52、151 操作/113 路径/302 Schema。公开目录实际为 23 available / 60 pending；151 个不同 SDK/API/目录/环境场景分批通过，全部 Schema 与运行时操作再次核对。4591 个本地文档链接/锚点通过，新增 SDK 环境实际安装且 wheel 资源核验完成；未作为真实云账号或跨平台终验。

2026-09-14 I26g4d：规范仍为 rc.52、151 操作/113 路径/302 模型。仅 createMcpConnection 的 description 补充活动 Run 冻结只读权限在接受和启动前的限制；JSON 与上一提交相比只改变该说明，并与模块化 YAML 的对应字段一致。两份规范通过 openapi-spec-validator，全部 302 个 Schema 通过 Draft 2020-12 校验，运行时操作目录对齐。部分新请求由 201 改为 403 的兼容性影响和迁移说明见[变更记录](../breaking-changes.md)；57 个定向场景分批通过，4575 个文档本地链接/锚点已核对。

2026-09-14 I16i 即时记忆工具：没有公共 HTTP schema 变化，规范保持 rc.52、151 操作/113 路径/302 模型；与运行时操作目录核对通过。新增 remember_memory 属于模型工具，使用既有 Turn、Memory、Context、SSE 和恢复 API；来源含义与内部运行版本的回滚限制见[兼容性记录](../breaking-changes.md)。111 个不同定向场景分批通过，4551 个文档链接/锚点检查通过；未把本批工具参数新增为不存在的公共 HTTP 接口。

2026-09-13 独立 SDK：rc.51，151 操作/113 路径/302 模型不变。ProviderDefinition 增加可选 sdk_runtime_ref，旧字段省略与激活身份保留；严格客户端使用新 SDK 资源须升级类型，详见[兼容性记录](../breaking-changes.md)。456 行 JSON 与模块化 YAML 等价，仅版本及 ProviderDefinition 变化；两份规范和全部 Schema 校验通过。97 项相关验证包含实际 worker 与 HTTP 对话，完整范围及平台限制见 I07m3a 实施记录。

2026-09-13 内置 Provider 目录：rc.50，151 操作/113 路径/302 模型。新增两个只读目录 API 和 ProviderDefinition.integration_id，明确 83 项目录与 11 项协议选择的当前边界。456 行 JSON 与模块化 YAML 等价，仅版本、新路径/响应及选择字段变化；两份规范和全部 Schema 校验通过。接口盘点包含于 84 项相关验证，真实账户和 72 项 SDK 运行仍未验收，见 I07m2a 实施记录。

2026-09-13 模型思考强度与图片声明：rc.49，149 操作/111 路径/300 模型不变。ModelProfile 新增强度/档位字段并明确 vision 的用户声明优先，Context 返回实际请求强度。452 行 JSON 与模块化 YAML 等价，仅版本及两个模型变化；两份规范和全部 Schema 校验通过。API/模型/上传/契约等 107 个不同场景分批通过，具体范围与仍待实现的全目录 SDK 接入见 I07k/I07l 实施记录。

2026-09-13 总上下文窗口配置：rc.48，149 操作/111 路径/300 模型不变。ModelProfile 支持 context_window_tokens 与旧 max_input_tokens 二选一，预留本次输出额度；Context 读回总窗口、实际输出上限及输入额度。452 行 JSON 与模块化 YAML 等价，仅版本和两个模型变化；两份规范及 300 个 Schema 校验通过。141 个不同场景分批通过，失败诊断、局部重跑及真实环境边界见 I07j 实施记录。

2026-09-13 外部文件与命令快照核对：rc.47，149 操作/111 路径/300 模型不变。补充 external_file 的冻结字段/内容/证据归属、显式 artifact_status=unavailable、人工材料规范产物及 Run 可发现性；命令快照要求实际记录、所属关系、清单及全部字节。452 行 JSON 与模块化 YAML 全量等价，仅版本及四处已审核说明变化，两份规范通过校验。测试范围及真实环境限制见 I26g4c 实施记录。

2026-09-11 文件快照核对批次：rc.46，149 操作/111 路径/300 模型不变。OperationResolution.result 与 resolveOperation 补充副本文件工具冻结字段、完整快照的归属/字节/状态验证、显式 snapshot_status=unavailable 及缺失侧空引用规则；listRunArtifacts 和 Artifact.origin 补充快照引用可发现性与可选角色说明。452 行 JSON 与模块化 YAML 全量等价，仅版本及上述说明变化；两份规范及全部 Schema 校验通过。160 项定向回归含 API 盘点，另 2 项补充边界、38 项查询/附件/恢复回归通过（有重叠）；具体范围及尚未取得的发布证据见 I26g4b。

2026-09-11 本地效果核对批次：rc.45，149 操作/111 路径/300 模型不变。OperationResolution.result 与 resolveOperation 补充接受变更的冻结 JSON 结果、受控进程字段/日志校验、null 的明确未知语义及人工日志的规范化产物 ID。452 行 JSON 与模块化 YAML 等价，两份 OpenAPI 和全部 Schema 校验通过；110 项定向回归包含接口盘点，旧空回执兼容及恢复另 7 项通过。范围及剩余文件快照/真实环境验收见 I26g4a 实施记录。

2026-09-11 MCP 核对批次：rc.44，149 操作/111 路径/300 模型不变。补充 OperationResolution 的原生 MCP 产物、布尔轮次类型、支持的提问范围、错误状态和结果保留语义；同步人工参考和恢复说明。452 行 JSON 与模块化 YAML 等价，两份规范和全部 Schema 校验通过；接口盘点 2 项通过。94 项相关回归及后续 12 项恢复/工作流验证的具体范围见 I26g3，未把外部服务或其他操作系统计为已验收。

2026-09-11 权限接口批次：rc.43，149 操作/111 路径/300 模型。新增 ToolPermissionSettings，ServiceSettings、SettingsPatch、WorkspaceConfigurationPatch 接入 permissions；项目 effective.permission_layers 独立保留两层限制。452 行 JSON 与模块化 YAML 等价，两份规范与全部 Schema 校验通过。对应权限、原生动态工具和审批回归见 I26g2。

2026-09-11 操作核对批次：rc.42，149 操作/111 路径/299 模型。OperationResolution.result 和 resolveOperation 补充 Gist/Git 成功回执的条件必填及冻结范围语义；错误 422 保持 unknown。结构未改变，按已持久化所有者选择结果校验。模块化 YAML 与 451 行 JSON 等价，两份规范及 299 个 Schema 通过校验；67 项定向回归通过，真实本地 commit/push/pull 的已成功效果不重发。完整需求证据边界见[验收台账](../../../verification/core-service/acceptance-ledger.md)。

2026-09-11 SSE 恢复批次：rc.41，149 操作/111 路径/299 模型。ToolCallDeltaEventPayload 补充 message_id/block_id、arguments_reset 与 source，保持旧载荷兼容；流式参数以 ContentBlock.text、完成参数以 data 表达。451 行 JSON 与模块化 YAML 等价，两份规范和全部 299 个 Schema 通过校验。本批实际原生模型/工具/输入/审批/消息事件均按 ServerEvent 校验；具体恢复与剩余边界见 [I26f](../../../history/core-service/features/sse-recovery.md)。

2026-09-10 字段与 HTTP 契约批次：rc.40，149 操作/111 路径/299 模型。补充 GitJobResult.diagnostics 与 OAuth 时间约束说明；451 行 JSON 与模块化 YAML 等价，两份规范及全部 Schema 通过标准校验。运行时的 209 个同名模型已输出字段和共有字段基础 JSON 类型持续检查通过，12 个非空字段的错误 nullable 声明已修正；运行时响应统一声明 X-Request-ID。具体输入、能力和错误/下载头的失败复现与回归记录见 I26e；复杂条件、动态输入及全部 SSE 跨模块语义尚不能据此宣称已验收。

2026-09-10 调用契约批次：rc.39，149 操作/111 路径/299 模型。补全四个修改操作必需的幂等请求头，落实 MCP 工具目录的会话筛选。统一比较运行时与设计规范的路径/方法、操作标识、参数及必填标记、请求正文必填/媒体类型和成功状态码/媒体类型，全部匹配。451 行 JSON 与模块化 YAML 等价；两份 OpenAPI 标准验证及 299 个 Schema 校验通过。该检查不涵盖全部字段的语义等价、所有错误分支或真实外部服务效果；实际功能和剩余边界见 I26d 实施记录。

2026-09-10 检查点保留批次：rc.38，149 操作/111 路径/299 模型。保护原因标记描述已同步；两份 OpenAPI 通过标准校验，修改模型与分发 JSON 一致，299 个模型 Schema 有效；运行时路径/操作标识全部匹配。

2026-09-10 运行中压缩批次：rc.37，149 操作/111 路径/299 模型；CompressionResult.apply.effective_at 支持 next_model_call。模块化 YAML 与 JSON 等价、299 个模型 Schema 校验通过。

2026-09-10 索引重建批次：rc.36，149 操作/111 路径/299 模型。新增重建、列表、取消及关联模型；设计与运行时操作标识、路径对应。模块化 YAML、分发 JSON 与全部模型 Schema 通过标准校验；真实 Provider/容器和全服务验收仍未完成，详见[实施记录](../../../history/core-service/implementation.md)。

2026-09-09 工作流工具批次：rc.33，设计与运行时均为 146 操作/109 路径，设计 296 个模型。澄清未完成 run_workflow 调用期间的引导语义；模块化 YAML 与分发 JSON 均通过 OpenAPI 标准验证。实现验证及完整回归的具体边界见[实施记录](../../../history/core-service/implementation.md)。

2026-09-09 安装批次：rc.28，设计 146 操作/109 路径/296 模型；增加 InstallationSettings 和安装归档/Job 引用、工作流模板读回。模块化规范与分发 JSON 验证等价，运行时 143 操作/106 路径。75 项安装/资源/配置/升级及 31 项 MCP/OAuth/Skill 回归通过，真实本机索引 wheel 安装与错误哈希验证见实施记录。

2026-09-09 当前校验：rc.27，设计 146 个操作、109 条路径、295 个模型；模块化 YAML 与分发 JSON 等价校验通过。补充 executeCommand 的 412 版本冲突，以及手动压缩预览 usage、应用 effective_at。运行时实测 135 个操作、100 条路径。测试结果及真实外部联调边界见实施记录。

I10b/I09e 实施增补（2026-09-07）：API rc.14 数量与结构保持不变；澄清登记 Operation 前拒绝的工具调用也可携带 null operation_id。普通文件写入的收据、前后 Artifact 和 unknown 状态通过既有消息/Operation/产物契约读回。本批再次校验模块化与分发规范等价、OpenAPI 标准及 284 个 schema，运行时仍为 74 操作/59 路径。应用回归结果见实施记录。

最新实施校验（2026-09-07）：`1.0.0-rc.14` 允许无副作用的只读 `tool.execution.operation_id` 为 null，仍要求字段出现。设计 146 操作/109 路径/284 模型，运行时 74 操作/59 路径；模块化 YAML、分发 JSON 等价、OpenAPI 标准与全部模型校验通过，原生只读工具实际产生的事件通过设计 Schema 校验。本批应用测试结果见[实施记录](../../../history/core-service/implementation.md)。

前一批实施校验（2026-09-07）：`1.0.0-rc.13` 落实 D69–D74，补齐异步提案、FileState/两端前置状态、审核与合入、显式放弃和刷新基线。设计 146 操作/109 路径/284 模型，运行时 74 操作/59 路径。两种标准与语义一致性通过；一次完整回归 601 通过、3 跳过，后续受影响模块 52 通过、1 跳过。

前一批实施校验（2026-09-07）：`1.0.0-rc.12` 落实 D63–D68，新增 WorkingCopySettings/WorkingCopyJobResult、准备任务和实际捕获时间字段。设计 145 操作、108 路径、280 schema；运行时 67 操作、53 路径。两种标准与语义一致性通过；完整回归 576 项通过、3 项宿主权限跳过，后续边界修复的 27 项与 2 项定向测试通过。

前一批实施校验（2026-09-07）：`1.0.0-rc.11` 落实 D59–D62，增加独立检索开关/预算、ContextSource 和实际输入审计字段。设计 145 操作、108 路径、278 schema；运行时 66 操作、52 路径。两种 OpenAPI 标准与语义一致性校验通过；完整回归 518 项通过、2 项权限跳过，后续取消边界修复的 18 项运行链回归通过。以下保留历史批次记录。

[返回文档总索引](../../../legacy-documentation-home.md)

日期：2026-09-06。范围为 API 文档与机器规范，不是应用功能测试；没有启动 ZeekAgent 服务或调用 Provider/MCP/GitHub 外部业务操作。

## 产物与覆盖

| 项目 | 结果 |
|---|---|
| 操作 | 141，operationId 唯一 |
| 路径 | 105，所有模板参数都有必填定义 |
| 数据模型 | 271，包含请求、响应、异步 Job 结果与 SSE 载荷 |
| 原契约覆盖 | 原运行契约的 132 个既有方法/路径均覆盖，遗漏 0 |
| 更新后契约对齐 | 运行契约与 OpenAPI 均为 141 个操作，遗漏 0 |
| 补全入口 | 9 个，承接既有行为的读回、刷新、回调和证据核对 |
| 本地规范引用 | 3,445 个均可解析 |
| 单文件一致性 | 模块化 YAML 展开后与 JSON 逐项相同 |
| 文档导航 | 3,238 个本地文档链接/锚点检查通过；122 个原需求 ID 保持唯一 |
| 规范分片 | YAML/JSON 每文件均低于 1,500 行；Markdown 不受此限制 |

新增的 9 个明确入口为：工作区配置 PATCH、单消息 GET、单操作 GET、操作证据核对 POST、单 Grant GET、模型发现 POST、安装计划 GET、OAuth 回调 GET、指定工作流版本 GET。它们均补全现有能力的协议路径，不增加新的 Agent 执行模式。

## 实际执行的检查

- `openapi-spec-validator 0.9.0`：模块化 YAML 与单文件 JSON 的 OpenAPI 3.1 校验通过。
- `jsonschema 4.26.0`：所有模型符合 JSON Schema 2020-12；407 个请求/响应/参数/模型/SSE 示例通过对应模型校验，包含 13 类成功 Job 的具体结果。
- 19 个反例按预期拒绝：V1代码节点、音频输入、未知请求字段、env凭据携带持久 secret、口令来源、replay缺预览、edit缺参数、拒绝审批却申请Grant、应用压缩缺预览、PTY输入、workspace搜索缺工作区、冲突文件选择、skip缺替代输出、model命令缺模型、模式命令缺会话/版本、debug skip缺输出、凭据响应泄露secret、成功Job缺结果、Job类型与结果不匹配。
- OpenAPI 根及所有本地分片引用解析、operationId/路径参数、无客户端认证/V2入口排除检查通过。
- 人工核对了异步202、强版本检查、SSE wire类型及attempt/generation、公开Gist预览、凭据不回显、五类工作流节点和分叉/恢复边界。

验证依赖安装在临时隔离环境中，未修改服务的依赖锁或创建应用项目。生成/校验脚本不作为仓库交付物保留。

## 文档归类复核（2026-09-06）

将 52 个既有文件迁移到需求、架构、API 和框架能力核验目录，新增总索引，补齐返回导航，更新 Markdown 路径、OpenAPI 相对引用和校验命令。

| 检查 | 结果 |
|---|---|
| 文件完整性 | 52 个既有文件全部保留；新增索引后共 15 个 Markdown 文件、38 个 YAML/JSON 规范文件 |
| 原文与分发副本 | 原始功能蓝图、OpenAPI 单文件 JSON 的 SHA-256 与迁移前一致 |
| YAML 修改范围 | 逐文件核对，仅调整相对引用路径，未修改接口结构或示例 |
| 文档导航 | 3,288 处本地链接与锚点检查通过 |
| 规范引用 | YAML 与 JSON 合计 6,514 处引用可解析，按出现次数统计，包含两种格式中的重复引用 |
| OpenAPI 标准校验 | 使用 `openapi-spec-validator 0.9.0`，迁移后的模块化 YAML 与单文件 JSON 均通过 |
| 规范内容一致性 | 模块化 YAML 展开并归一化引用后，与单文件 JSON 逐项一致 |
| 覆盖与文件大小 | 141 个操作、105 条路径、271 个模型、122 项唯一需求 ID 保持完整；规范文件均未超过 1,500 行 |

本轮仅复核目录迁移涉及的规范、链接、引用与内容一致性。前述 407 个有效示例及 19 个反例为 API 文档编制时的检查记录，本轮未重复执行；没有运行应用测试或全量测试套件。

## 仍须实现阶段验证

2026-09-06 D40 增补：设计版本为 1.0.0-rc.4，143/106/274 数量不变；V1 Limits 移除 token_budget/cost_budget，相关硬预算转 V2，用量展示与运行保护保留。两种规范完全一致，OpenAPI 标准、274 个 schema 及受影响示例校验通过；运行时实际范围仍按实施记录发布。

2026-09-06 备用模型增补：设计版本为 1.0.0-rc.5，143/106/274 数量不变。Attempt、AttemptEventPayload 与 UsageEventPayload 增加可空 model_ref，区分每次实际派发的模型；旧记录可保持未知。两种规范一致、标准与全部 schema 校验通过；当前运行时 36 个操作、26 条路径。模型发现的未知能力结构 Q41 仍待确认，尚未修改其契约。

2026-09-06 D41 增补：用户接受独立发现结构，设计升级 1.0.0-rc.6，143 个操作、106 条路径、275 个模型。增加 DiscoveredModel；发现 Job 返回该结构，ModelPage 可组合它与严格的 ModelProfile。两种规范一致、OpenAPI 标准及 275 个 schema 校验通过。当前运行时提供 39 个操作、29 条路径。

2026-09-06 D39 增补：设计版本为 1.0.0-rc.3，143/106/274 数量不变；ServiceSettings/SettingsPatch 增加 nullable `default_model_ref`，空字符串无效。模块化与分发规范一致，OpenAPI、全部 schema 及受影响默认值/清空示例通过。运行时接口仍按实施记录的实际范围发布。

2026-09-06 D38 增补：设计版本为 1.0.0-rc.2，现有 143 个操作、106 条路径、274 个模型。新增问题/输入 GET 与三种模型，RunSnapshot 增加对应首批集合；既有 POST 行为保持。完整展开模块化 YAML 并归一化引用/判别映射后，与分发 JSON 逐项一致。两种规范的 OpenAPI 标准验证、274 个模型的 JSON Schema 验证，以及三个受影响响应示例均通过。此前 141/105/271 和 407 个示例的数字属于历史版本记录，本次未重复无关示例及应用全量测试。

2026-09-06 实施补充：D36/D37 已同步首次订阅及重连游标选择规则，模块化 YAML 与分发 JSON 的对应操作描述一致。使用服务锁定环境中的 openapi-spec-validator 0.9.0 重新校验两种设计规范，均通过；本次未改变 141/105/271 的设计数量。实际服务已有单独生成的 OpenAPI，验证与实现范围记录在[实施记录](../../../history/core-service/implementation.md)，不能把历史文档编制阶段的“没有应用实现”当作当前进度。

2026-09-08 强制提及增补：UserInput 描述轮次/引导强制引用，RunInputCreate 的 answer 分支要求 mentioned_agents 为空；Context 的 Agent 来源审计字段已接入实际调用。模块化 YAML 与 434 行分发 JSON 等价，284 个 Schema 校验通过；运行时仍为 83 操作/65 路径，完整设计数量不变。应用回归见[实施记录](../../../history/core-service/implementation.md)。

Schema 校验不能证明文件系统写入隔离、原子审核、权限匹配、CAS事务、OAuth state/PKCE、工作流循环/reducer、模型兼容、真实SSE断线补发和不确定副作用恢复已正确实现。这些仍需在服务实现后进行针对性测试。

2026-09-08 rc.15：新增 PipelineSettings/IntentDecision，阶段资源与事件增加 details/intent；146 操作、109 路径、286 模型。模块化 YAML 与 436 行分发 JSON 等价，286 个 JSON Schema 及两份 OpenAPI 标准验证通过。应用完整回归为 948 通过、6 跳过；具体功能覆盖与未验收边界见实施记录，不能把规范完整度当作全部接口已经实现。

2026-09-08 rc.16：增加 VerificationSettings/VerificationCheck/VerificationReport、Invocation.structured_result 和阶段 generation。146 操作、109 路径、289 模型；439 行分发 JSON 与模块化规范等价，所有 Schema 和两种 OpenAPI 标准验证通过。新增字段已进入实际执行、快照和事件回归；具体范围与测试记录见 I13b。

2026-09-08 rc.17：增加 ForkSettings/FileBoundary，分叉响应附带具体边界与下载引用；无工作区的 file_snapshot_ref、空有效前缀的 projection_boundary 允许 null，补齐版本冲突 412。146 操作、109 路径、291 模型；441 行分发 JSON 与模块化规范等价，全部 Schema 及两种规范通过标准校验。实际 86 操作/68 路径；完整回归及两项旧夹具调整后的定向验证见 I14a。

本次未运行应用测试或全量测试套件，因为没有新增业务实现；规范与示例验证已覆盖本次文档交付所需检查。


## I17d · rc.20

新增 ContextSettings 并关联服务/项目配置。设计保持 146 个操作、109 条路径，模型增至 292 个；模块化规范与 442 行单文件 JSON 一致。运行时仍为 91 个操作、72 条路径；本批自动摘要通过已有 Context、Artifact 与调用读回，不新增占位接口。

### rc.23：Skill 与目录指令来源

Context 增加可选 `skill_sources`、`instruction_sources`，分别指向实际注入的冻结 Skill 版本和 AGENTS.md 不可变产物。146 操作、109 路径、292 模型不变，442 行单文件 JSON 与 YAML 同步；两者标准验证和全部 JSON Schema 校验通过。运行时现为 98 操作、76 路径。

### rc.24：MCP 持久启动任务

新增 McpConnectionJobResult 与 Job 的 mcp_connection 分支，连接资源补充 job_id。YAML、443 行单文件 JSON 与全部 Schema 验证通过；146 操作、109 路径、293 模型。实际运行时为 108 操作、81 路径，尚未实现的授权/工作流等操作继续以任务清单为准。

### rc.25：OAuth 回调与状态引用

Authorization 增加 callback_url；回调支持稳定别名及可选 RFC 9207 iss，明确参数上限与单次 state。McpStatusEventPayload 补充 authorization_id/tool_id。设计保持 146 操作、109 路径、293 模型；运行时三个授权 API 已接入，达到 111 操作、84 路径。原生 OAuth 协议与本地 MCP 服务的测试不代表外部账户或全部平台已验收。


2026-09-19 ST04：rc.68 全量固定清单收尾，3,494 通过、8 环境跳过、0 失败。Schema、示例、模块化一致性、运行时调用契约均通过；源代码提交 252bf8b，具体分组过程及人工补验范围见[实施记录](../../../history/core-service/implementation.md)。


2026-09-19 STA：rc.69，152 操作/114 路径/315 Schema，新增标题 Job 类型和会话标题任务读回入口。设计/运行时规范、全部 Schema、新接受与读回示例、YAML/JSON 一致性通过；114 项去重定向验证通过，没有重新全量回归。兼容性重点为临时标题、异步最终用量和新增 Job 枚举，见[迁移记录](../breaking-changes.md#rc68--rc69首轮优先与异步标题)。

2026-10-12 rc.79：新增异步 Agent 任务监督的4个接口和8个模型，Run与run.status的awaiting_children投影同步；164操作/123路径/331模型。AgentTaskMessagePage明确next_cursor递增分页及检查点确认送达。模块化YAML与内聚JSON均通过openapi-spec-validator，bundle一致性1项及客户端5项契约测试通过。调用语义见[异步任务监督接口](../../../../reference/api/async-agent-tasks.md)；实际执行与恢复仍需结合本轮后端实施记录，不能用接口校验证明调度正确性或性能收益。


2026-10-12 发布前清理：删除退役的changeset应用／放弃／决策入口及旧字段，当前为161操作／120路径／325模型。后端当前用例2848通过、1086环境跳过，设计与运行时契约回归通过；客户端5项契约检查及生成一致性通过。旧数据库升级链已删除，旧数据保留；具体范围及验证限制见[发布前清理记录](../../../history/core-service/features/pre-release-cleanup.md)。

---
status: expired
reviewed: 2026-10-16
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# API 兼容性与破坏性变更记录

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

[返回索引](../../legacy-documentation-home.md) · [API 参考](api-reference.md) · [OpenAPI](../../../reference/api/openapi/README.md)

用户于 2026-09-13 要求：后续对 API 的破坏性变更必须单独记录。本文件从 rc.50 开始持续维护，不将“新增接口数量”作为兼容性证明。

## 1.0.0-rc.89：完整 Agent 与节点作用域

新增 `AgentTaskContract.role_brief/read_paths`、`AgentNode.write_scope`、`Invocation.input_snapshot_id/phases`，同步文件/子树范围模型。数据库为 `current-10`，会话图 `zeek-agent-v2`，workflow 编译器 `zeek.workflow.compiler/2`；旧数据库及检查点不提供兼容执行。接口未新增产品模式，也没有增加 Deep Agents 依赖。详见[实现说明](../../../implementation/core-service/create-zeek-agent.md)。

## rc.87：删除旧 Token 配置字段与 current-8（2026-10-18）

直接删除 ContextSettings.trigger_fraction、summary_max_output_tokens、summary_chunk_tokens，PipelineSettings.intent_max_output_tokens，以及 MemorySettings.max_injected_tokens。服务设置、工作区配置、新冻结配置、工作区导入／导出 schema 和桌面生成契约不再提供这些字段；提交旧字段包括 null 都作为不支持的配置返回 422。客户端须同步同版契约，没有旧字段别名、忽略或兼容期。仍为 163 个操作、123 条路径和 342 个模型。

配置快照发生不兼容变化，数据库标记为 current-8；current-7 保持原样并拒绝打开，不进行隐式转换、修改检查点摘要或自动清库。新空目录可正常初始化；默认开发数据的重置必须取得本轮明确授权。原生模型容量、历史用量、完成回执、权限、文件归属、隔离与当前格式恢复校验保持。详见[移除范围与存储边界](../../implementation/core-service/token-budget-removal.md#配置存储与恢复)。

## rc.86：通用工作任务与 current-7（2026-10-17）

移除六种内置子 Agent、delegate_task、sub_agents、任务输入 agent/result_format 及工作流预绑定子角色。新增 DelegationPolicy、任务 title/purpose/template_ref/requested_capabilities、服务冻结绑定、命令检查配置及 Invocation.task_id/title/command_check。VerificationCheck 使用 executor=command/worker，命令检查须有 command；Development 保存共同修复账本。HTTP 操作和路径数不变，机器模型共 342 个。

不转换旧冻结格式，不隐式清库。首次验收采用独立 current-7 profile；用户随后授权不备份旧开发库，改为初始化默认 `core-dev` 数据库并恢复正常启动。该授权是本次开发维护操作，产品不会自动清库。工作区项目文件不迁移、不删除。见[通用工作 Agent](../../implementation/core-service/generic-work-agents.md)及[默认库切换记录](../../verification/core-service/current7-default-full-regression-2026-10-18.md)。

## rc.85 字段移除：累计运行时限（2026-10-16）

删除 `Limits.run_active_seconds`：服务设置、工作区设置、能力响应与配置快照不再提供该值，提交此字段会作为不支持的配置拒绝。严格客户端须同步生成契约；Studio 设置同步移除输入项。操作数、路径数及模型数不变。主 Agent、工作流及主 Agent 等待子任务时均不再因累计耗时暂停；工具超时、有界恢复、无进展检测和安全停止保留。

删除续跑表 `active_origin_ms` 和内部配置 `prior_active_ms`，数据库格式改为 `current-6`；不提供旧格式转换或默默清库。启用当前代码须使用新的空 profile，不直接复用旧目录；拷贝配置前也须移除已删除的字段，凭据不能仅凭引用恢复。旧数据库保留供原版本使用，未经确认不替换、不清空。详见[执行边界](../../implementation/core-service/agent-execution.md#运行时长与防失控边界)。

## rc.85 字段扩展：模块验证流水线（2026-10-16）

保持 API 版本 rc.85 及 163 个操作、123 条路径，新增八个模块合同／状态模型后共 340 个模型。`Development.module_pipeline` 保存开发任务内的流水线状态；`AgentTaskContract.owner_key` 绑定计划负责人，`AgentTask`／`AgentTaskSummary.module_inputs` 记录实际采用的上游版本。五个新增流水线控制入口属于模型工具，不新增 HTTP 路径或 SSE 类型。

严格字段解析及类型生成客户端须同步当前契约；桌面 TypeScript 模型和 schema 已按同版规范重新生成。数据库仍为 current-5，状态保存在现有开发目标快照，不新增表或旧格式迁移。现行文件归属、未知效果核对、模式交接和恢复边界保持；不为尚未发布的格式新增兼容分支。行为与验证范围见[模块验证实现](../../implementation/core-service/module-verification.md)。

## rc.85：会话活动与统一停止（2026-10-16）

新增 `GET /sessions/{session_id}/activity`、`POST /sessions/{session_id}/stop`，返回 `SessionActivity` 及其资源状态条目；停止请求 `SessionStop.expected_version` 须与 `If-Match` 一致，并要求独立幂等键。停止不隐含删除，DELETE 仍独立核对并拒绝活动或未知效果。Studio 串联两个步骤实现「停止并删除」，不再要求用户手动结束暂停任务。

`JobStatus` 增加 `cancelling`，严格枚举客户端须同步生成契约；该状态不等于 cancelled，工作区占用和可见阻塞要保持到执行器退出。当前 163 个操作、123 条路径、332 个模型；数据库仍为 current-5，无迁移或旧格式兼容层。旧客户端可继续调用原 DELETE，但不会自动获得统一停止交互。当前同步更新桌面契约，不提供枚举降级分支。

## rc.84：本地输出速率（2026-10-15）

增加 `GET /runs/{run_id}/output-rate` 和 `ModelOutputPerformance`／`OutputRate` 两个模型，`Attempt.output_performance` 保存调用结束时的测量。当前共 161 个操作、121 条路径、329 个模型。实时为有界内存窗口估算，终态为任务范围内的加权平均，未知值不补造；无新 SSE 事件、数据库迁移或用户数据重置。具体口径见[输出速率实现](../../../implementation/core-service/model-output-rates.md)。

每项破坏性变更须记录：首次生效版本、受影响路径/字段、旧行为与新行为、受影响客户端、迁移步骤、兼容期或回滚限制，以及相应验证。删除/改名、字段类型或枚举缩减、新增必填参数、状态码/分页/SSE/幂等语义变化、改变原有效请求的权限要求，均须检查。新增枚举或响应字段对严格客户端的影响也须说明。

## rc.83 运行权限语义与 current-5 持久化（2026-10-13）

公开字段、操作数和 API 版本保持不变，内置 Build／UltraBuild 新增[自动任务约束](../../implementation/core-service/task-constraints.md)。明确禁写、文件／目录范围和排除项会在工具执行层强制检查，范围不清时运行进入现有 `waiting_input` 流程。关闭普通意图阶段不再意味着跳过任务范围判断；新用户输入在效果准入前需要处理，恢复时可能增加一次模型请求。

新增任务约束表后仅支持数据库 `current-5`，无旧格式转换或兼容分支。已有 `current-4` 数据应保留备份并使用新的空环境，程序不自动重置用户数据。新客户端界面入口不是运行的前提：复用既有问题、上下文和工具错误展示；HTTP／SSE 的现有结构仍适用。

## rc.82 → rc.83：移除独立 Plan 模式（2026-10-13）

保持 160 个操作、120 条路径、327 个公开模型。内置主 Agent 只保留 `deepbuild`（界面 Build）和 `ultrabuild`；内置 Agent 共八个。已删除 Plan 定义、提示、规划子图、规划专用委派、前端模式项及计划完成卡片，没有将它改名保留为子 Agent。架构分析等通用专家和用户自定义 Agent 能力继续保留。

- `CommandExecute.name` 删除 `plan`，命令目录不再提供 `/plan`。`plan` 和 `builtin:plan` 不再能解析为内置 Agent；配置不能再将其作为内置默认模式或继承来源。
- `IntentDecision.intent` 删除 `plan`，并删除 `needs_plan`。仅讨论／设计／提出方案的请求使用 `question`，在普通模型循环中遵守用户范围；需要强制禁止写入时由会话只读权限约束。
- `PhaseSummary.phase`、`PhaseEventPayload.phase` 删除 `plan`。主图不再保存 `plan_finished`，也不再为计划完成卡片产生特殊时间边界。
- 冻结 Agent 绑定删除 `policy_mode`，权限限制删除 `plan_write_exception`。`.plan/` 与其他工作区目录同等对待，不再存在计划文件写入特例或文本专用写工具 schema；通用会话／Agent／工具／文件归属限制仍执行。
- 持久化冻结配置和检查点格式变化，数据库版本改为 `current-4`。应用未发布，不保留旧字段、旧节点恢复或旧格式转换分支；旧数据库必须完整备份，使用新的空开发目录。不同运行时格式的检查点不能混用。新格式的历史、断点、分叉、回放和模式交接仍须通过各自验证。

客户端必须重新生成 rc.83 类型和校验器，与对应服务运行时一起更新。当前行为见[Agent 执行流程](../../implementation/core-service/agent-execution.md)，验证及开发数据库处理见[实施记录](../../verification/core-service/plan-mode-removal-2026-10-13.md)。安装技能／插件的 InstallationPlan 是独立功能，不属于 Agent Plan 模式，本次保留。

## rc.81 → rc.82：UltraBuild 验收与子任务事件（2026-10-13）

当前接口为 160 个操作、120 条路径、327 个模型；无数据库表结构或格式版本变更。应用尚未发布，本批不提供旧事件载荷回退或历史数据库迁移。

- `subagent.event` 以必填 `kind` 区分 `invocation`、`task` 和 `message`。调用事件保留调用身份和状态；任务分支表示取消请求；消息分支表示排队或累计送达确认。普通任务状态流转仍由持久任务协调事件记录承载，没有新增重复 SSE。原先单一 invocation 形状不能描述实际任务/消息生产结果，本次同步类型定义与真实生产者。严格客户端必须更新三个互斥分支，不应把 `task` / `message` 当作 invocation。
- `VerificationCheck.required` 默认为 `true`。启用并被选中的必需检查不能通过自报 `skipped` 放行；缺失、失效、失败或阻塞的必需证据不能完成开发任务。显式 `required: false` 允许可选检查跳过，`enabled: false` 仍是用户配置的禁用。本字段是当前配置语义，不增加历史格式分支。
- developer 子任务使用 `DeveloperReport`，逐项返回 `criterion-1..N` 的结果和证据，服务端校验执行回执并附加文件版本。`ready` 仅表示已交付，仍须主 Agent 验收。无参数 `get_agent_tasks` 返回简要状态，指定 `task_ids` 才返回完整交付证据；该变化属于模型工具协议，HTTP AgentTask API 保持完整资源结构。
- 事件游标、消息幂等、检查点送达确认、任务内文件归属和代次隔离保持原语义。未清空用户数据，已有历史仍可查询和回放；升级后的新执行使用当前严格契约，不承诺混用新旧运行时继续执行。

实现与验证结果见 [UltraBuild 优化报告](../../verification/core-service/ultrabuild-optimization-2026-10-13.md)。

## 发布前清理：仅支持当前格式（2026-10-12）

应用尚未发布，不设置历史兼容期。删除双重子 Agent 并发限制、旧 Build 内置入口、运行工具版本分支、旧权限默认值、模型输入容量别名、旧文件编辑格式、私有工作副本应用流程和数据库升级链。只保留当前格式；用户明确要求保留旧数据文件，另用干净目录验证。不会在启动时转换现有开发数据库。

当前接口删除 changesets 的 decisions、apply、abandon 三条入口及对应模型；ForkCreate 不再接受 file_snapshot_ref；模型配置必填 context_window_tokens；ServiceSettings／SettingsPatch／WorkspaceConfigurationPatch 不再包含 permissions；Limits 仅保留 subagents_per_run 并将备份保留项命名为 database_backups。UI 显示 Build，内部仍使用 deepbuild。当前规格为161操作、120路径、325模型。

当前任务的安全切换、持久消息、文件归属、审批、幂等和检查点恢复继续保留；SDK／MCP 原生协议适配不属于应用旧版本兼容。范围和验证见[实施说明](../../history/core-service/features/pre-release-cleanup.md)。以下带版本的段落为历史记录，不再承诺当前程序读取其中的旧格式。

## rc.76 → rc.77：开发协作策略与新默认模式

`AgentDefinition` 新增可选 `collaboration_mode`，值为 legacy、ultrabuild、deepbuild；严格解析新增内置 Agent响应的客户端须更新合约。HTTP操作、路径和模型数量仍为156／116／318。新会话在没有显式模式或工作区默认项时选择 UltraBuild；已有会话和明确的 build引用仍沿用旧行为。依赖旧工具组合的调用方应显式指定 `builtin:build`，不要依赖新会话的隐式默认值。

新接受运行冻结 v39 工具契约，数据库迁移至0037，加入持久开发任务、事件和文件归属。旧冻结运行仍用原配置；新增字段的 legacy默认值不进入旧对象序列化。新模式不允许嵌套 `run_workflow` 或任意子 Agent Shell，可使用受控文件工具与 Windows只读快照验证；独立工作流与旧 Build 保持兼容。回滚须恢复升级前备份，不能让旧服务读取新数据库。完整能力边界与验证见[v39实施说明](../../history/core-service/build-mode-evolution.md)。

## rc.74 → rc.75：会话独立思考强度

SessionFromMessage、Session 和 SessionPatch 新增可选 `reasoning_effort`。旧请求省略字段保持原行为；null 继承模型默认，PATCH 省略保持当前设置。已接受运行保留冻结参数，不修改 Provider 全局配置。格式与模型能力在新轮次接受前校验，见[完整语义](../../../implementation/core-service/session-model-settings.md)。

严格响应解析器和工作区导出包校验器需要更新新增字段，操作/路径/模型数量保持154/114/316。数据库升级到0036，旧会话默认null且不改模式/权限；分叉继承设置，导入随模型引用一起清除。回滚需恢复升级前已验证备份，不能让旧服务读取新数据库。

## rc.50 → rc.51：独立 SDK 环境

本阶段没有删除或改名既有 HTTP 接口，没有改变三个 protocol 枚举值，也不要求既有 Provider 新增必填字段。

| 变更 | 旧行为 | 新行为 | 兼容性与迁移 |
|---|---|---|---|
| ProviderDefinition.sdk_runtime_ref | 无此字段 | 新的 worker 接入类型使用不可变 SDK 环境引用 | 对既有三协议 Provider 可省略/null，序列化仍省略，旧客户端和旧冻结配置不需要改写；选择新 SDK 类型的客户端须使用新版模型 |
| ChatDeepSeek 内置类型 | pending，无法作为内置运行配置保存 | 独立 SDK 实现已验证，变为 available，要求 sdk_runtime_ref | 只扩展原先不可执行的类型；原自定义 OpenAI 兼容 DeepSeek 配置继续按原路径执行，不自动迁移 |
| worker 的运行前置条件 | 无此执行路径 | 缺失/损坏/平台不匹配的 SDK 环境明确失败 | 新功能前置条件；不会为旧协议配置自动下载依赖或改变授权 |
| 目录内容与 ETag | rc.50 的内置条目状态 | 已实现条目更新状态、约束及修订号 | 目录状态不是固定常量。客户端须依据实时目录处理；不能把固定的 available 数量当接口契约 |

严格按 rc.50 的 additionalProperties=false 校验新 SDK Provider 响应的客户端，会拒绝 sdk_runtime_ref。使用新 SDK 功能时需更新 OpenAPI/客户端类型；只操作旧配置时返回结构保持原样。SDK 环境引用只存标识，不接受任意 Python 可执行路径、SDK 导入路径或明文凭据。

结论：没有针对既有有效请求的破坏性变更，没有数据迁移或历史配置回写。新 SDK 资源需要新版客户端类型；其导出配置同样包含新字段，旧版本接收方须升级后使用。SDK 环境本身不随工作区资料导出，在目标机器须安装匹配锁或显式更新引用。

验证：97 项定向测试覆盖旧 Provider/冻结配置、插件安装、原生协议、新 SDK 运行和 API 盘点；旧配置的空字段省略及激活指纹保持原样。OpenAPI 保持 151 操作/113 路径/302 模型，仅 ProviderDefinition 新增可选字段。实际安装和平台边界见[SDK 运行说明](../../history/providers/sdk-runtimes.md)。后续破坏性变更继续逐项追加，不只修改机器规范。

## rc.51 → rc.52：常用 SDK 与新增原生协议

**严格枚举客户端有破坏性兼容影响。** ProviderProtocol 增加 `google_genai`、`ollama_chat`，不仅新 Provider 资源会返回新值，完整内置目录也会出现这些值；尚未使用新模型的客户端也须更新目录解析类型。旧三个协议、路径、参数必填性、幂等和 SSE 规则保留。

| 影响位置 | 旧行为 | 新行为 | 迁移要求 |
|---|---|---|---|
| ProviderDefinition.protocol | 三个枚举值 | 增加 Google/Ollama 两种原生协议 | 按 rc.52 更新生成客户端及枚举分支；不能把未知值当 openai_chat |
| ProviderIntegration.supported_protocols/default_base_urls | 只包含旧协议 | Gemini/Ollama 条目包含新枚举及对应地址键 | 更新目录响应校验；本批目录为 19 available / 64 pending，数量不是稳定 API 契约 |
| sdk_runtime_ref | ChatDeepSeek 使用 | 七个新增 SDK 类型同样必须提供已安装环境引用 | 安装精确平台锁后配置真实引用；不向旧非 SDK Provider 自动加字段 |
| 模型发现 | 原有三协议列表 | Google 原生分页、Ollama tags、Groq SDK 原生前缀 | 继续调用既有 models/discover Job 接口；未知模型能力保持 null，不自动生成 Profile |
| 结构化输出/流 | DeepSeek worker 路线 | Groq JSON Schema 模式按 SDK 使用非流式调用，完成后一个输出块 | 客户端不得要求所有模型调用必然有逐 token 增量；完成消息/用量仍按原契约读取 |

新增配置须同时填写对应 integration_id、protocol、sdk_runtime_ref、明确 base_url 和模型声明。`google_genai` 仅接入 Gemini Developer API v1beta；`ollama_chat` 连接已有 Ollama 服务。它们不是未指定 SDK 的通用自定义协议入口。原自定义 OpenAI 兼容 Gemini/Ollama 配置继续原样执行，不自动改 URL、鉴权、协议或能力。

没有业务数据库迁移或旧配置批量回写。启用新类型后不能直接降级至 rc.51 并期待其解析新配置/冻结运行：应先结束相关活动任务，恢复旧版本可读的配置、默认引用及依赖工作流；旧版本无法承诺恢复由新协议创建的执行。Sdk 环境锁是独立、不可变的，降级不应原地覆盖它们。

操作数量仍为 151/113，设计 Schema 数仍为 302。测试和真实环境范围见[本次能力变更记录](../../history/core-service/capability-evolution.md#10-能力与-api-变更记录持续追加)及[实施记录](../../history/core-service/implementation.md)。

## 2026-09-14：Agent 工具目录修正（rc.52）

修正 Agent.effective_tools 漏列 git_commit/git_push/git_pull/run_workflow 的问题，内置/自定义/继承的 Agent 读回不再为这些已实现项产生 unavailable_agent_tools。未知声明仍产生诊断，显式空列表仍覆盖继承值。

没有字段、类型、枚举、路径或鉴权要求变化，不构成破坏性结构变更，不需要数据库迁移，OpenAPI 保持 rc.52。已持久化的目录快照在刷新时可能按原规则推进资源版本；客户端修改前重新 GET 并使用最新 ETag。effective_tools 是目录投影，不能代替具体 Run 的可用工具和派发权限判定；既有运行不会因本次修正获得新工具权限。

## 2026-09-14：即时记忆工具（I16i，rc.52）

本批没有删除/改名 HTTP 接口，没有增加公共请求必填字段、缩减枚举或改变既有 Memory 管理接口的权限要求。设计 OpenAPI 保持 rc.52，151 操作 / 113 路径 / 302 Schema，不需要数据库迁移。

| 变更 | 旧行为 | 新行为 | 客户端与回滚影响 |
|---|---|---|---|
| Build 定义及 effective_tools | 24 个固定工具，无即时记忆工具 | 增加 remember_memory，共 25 个 | 工具名称字段本来就是字符串列表；客户端不要硬编码名称全集或个数。目录版本可能推进，修改前重新读取 ETag |
| Memory 来源 | 手工 API、自动提取来源 | 工具写入包含会话、Run、用户消息 ID 与来源摘要 | source_ids 仍是通用 ID 数组，不能假定每项都是会话；原有来源规则未变 |
| 内部冻结执行版本 | 新运行冻结版本 32 | 新运行冻结版本 33；旧版本不新增工具 | 新工具描述增加模型输入开销，超窗沿用既有暂停/压缩规则。旧二进制无法解析版本 33，降级前需结束活动新版本任务，并使用兼容备份；不能直接恢复新版本 checkpoint |
| 新工具的恢复 | 无此入口 | Store 故障进入既有 recovery_required，修复后恢复同一 Run | 沿用现有 snapshot/resume 契约；不是新增 HTTP 状态枚举，不需人工构造外部 Operation 回执 |

`remember_memory` 的来源引用、只读限制及用户/当前项目范围仅约束这一新增工具，不影响既有 `POST/PATCH/DELETE /memories`。其 model-facing 参数不是公共 HTTP schema；详见[工具契约](../../history/core-service/features/memory-tools.md)。本批不构成 HTTP 结构破坏性变更，内部运行版本的降级限制已单独列明。

## 2026-09-14：MCP 可写挂载冻结权限（I26g4d，rc.52）

**这是有兼容性影响的权限行为收紧，不应仅因 Schema 未变就视为完全兼容。** 首次生效于 `fix(core): enforce frozen permissions for MCP container startup` 提交，API 规范仍为 rc.52。

| 项目 | 说明 |
|---|---|
| 受影响入口 | POST /api/v1/mcp-servers/{server_id}/connections，以及其隔离 stdio 后台启动 Job |
| 触发条件 | 会话存在活动 Run，其冻结用户/项目/Agent/父级等某层为 workspace_readonly；之后当前配置被放宽，申请 workspace_access=workspace_full |
| 旧行为 | 只检查实时权限和当前 Agent，可能返回 201 并允许可写容器启动 |
| 新行为 | 连接接受返回 403 permission_denied；已接受/批准的 Job 在实际启动前遇到此条件也拒绝，不创建容器 |
| 受影响客户端 | 依赖“放宽设置后即可给旧只读任务建立可写挂载”的客户端或脚本；不得自动重复批准或无限重试 403 |
| 迁移 | 完成或取消旧只读 Run，在当前权限下新建任务/连接；若业务仅需读取，则选择 workspace_readonly 挂载。新请求仍须满足其他层权限及启动审批 |
| 兼容期 | 不保留旧错误放行行为，不提供放宽冻结上限的开关；只读挂载和无冲突的正常可写连接维持原契约 |
| 回滚限制 | 没有数据库迁移或内部 Run 版本变化，但降级旧代码会重新引入权限缺口，不建议作为处理 403 的方式 |

已有 403 ErrorResponse、Job/Operation 和审批结构均未改变，无新增必填字段或路径。模块化 YAML、单文件 JSON 和运行时 OpenAPI 同步更新连接说明。13 个新增联合场景与相关回归见[配置恢复验收](../../history/core-service/features/configuration-continuation.md)及[实施记录](../../history/core-service/implementation.md)。

同键重试已接受请求仍返回原幂等响应；这里的 201→403 指需重新进行接受检查的新逻辑请求。缓存 201 不绕过现有 Job 真正启动前的权限复核。

## 2026-09-14：四种新增原生 SDK（I07m3d，rc.52）

新增 ChatFireworks、ChatTogether、ChatXAI、ChatPerplexity 的执行与平台锁；目录 revision 更新为 2026-09-14.1，23 available / 60 pending。没有删除/改名路径、增加必填字段、缩减枚举或改变既有有效请求的权限要求，**没有新的 HTTP 结构破坏性变更**；旧配置和核心依赖锁保持不变。

- 新选择这些 integration_id 时必须提供已安装的 sdk_runtime_ref。它们此前处于 pending，不能作为可执行配置保存，因此没有把既有可用配置改成缺字段失败。
- Perplexity 使用既有 openai_chat/openai_responses 枚举值，显式固定协议，不自动跳转。Fireworks 原生 base_url 使用 `/inference` 根，SDK 添加 `/v1`；已有自定义 OpenAI Fireworks 配置的 `/inference/v1` 语义不改变，不自动迁移两种接入。
- Provider 目录状态、协议数组、默认端点和 ETag 会随修订变化。客户端应读取目录，不能把原 19 个 available 或单协议数组当固定契约。
- 使用新 SDK 资源后降级到不认识这些执行类型的旧代码，不能期待恢复这些 Run；须先完成活动任务并恢复旧版本可读的配置。旧类型的运行不新增工具或协议权限。
- Perplexity 公开 reasoning_steps 被原样投影到已有 reasoning 内容块；没有新增消息/SSE 类型。强制 tool_choice 不受锁定 SDK 支持时保留失败，不静默丢弃。

OpenAPI 仍为 rc.52，151 操作 / 113 路径 / 302 Schema。安装步骤、函数工具/模型发现限制和实际验证见[接入说明](../../history/providers/partner-sdk-adapters.md)。提交：`feat(core): add Fireworks Together xAI and Perplexity SDK adapters`。


## 2026-09-14 · rc.52 / I07m3e：Cerebras、Nebius、SambaNova、Upstage

本批没有删除/改名接口、增加必填字段或改变协议枚举；OpenAPI 仍为 151 操作、113 路径、302 Schema。四个已有目录 ID 从 pending 变为 available，协议为 openai_chat，目录修订 2026-09-14.2；响应 ETag 随内容改变。客户端应重新读取目录，不把旧状态或固定数量作为常量。

新增类型要求显式安装对应 SDK 锁并配置 sdk_runtime_ref。原有自定义端点、Provider 配置和冻结 Run 不自动迁移；Cerebras 原生档位仅 low/medium/high，非法值明确失败，不把兼容协议接受某个字段理解为每个 SDK 都支持该值。Upstage 仅开放聊天，未增加文档解析入口。

修复既有 Perplexity 工具完成后的第二次调用：标准 tool_call 块直接交给原生工具转换，避免图片转换器抛出 ValueError。此前失败的有效工具续轮现在可继续；调用 ID、工具返回内容、公开 API 和权限语义不变。SambaNova 同类消息也按原生转换处理。

结论：没有针对既有有效请求的破坏性 HTTP 变更，无数据库迁移。启用新类型后不能直接降级至仍将其标记为 pending 的版本；应先结束相关活动任务并恢复旧版本可读的模型配置、默认引用和工作流。不可变 SDK 环境不应原地覆盖。116 个不同定向场景分批验证及运行限制见[本批接入](../../history/providers/additional-sdk-adapters.md)。


## 2026-09-14 · rc.52 / I07m3f：MistralAI、Baseten 与 ClovaX

三个已有目录 ID 从 pending 变为 available，目录修订 2026-09-14.3；协议均为 openai_chat，要求显式安装与配置 sdk_runtime_ref。目录内容及 ETag 更新，客户端应重新读取；不把 available 数量写成固定契约。原有自定义协议配置不会自动迁移。

新增 Mistral 路线读取原生 HTTPStatusError.response.status_code，按统一错误类别处理鉴权、限流和服务端失败；worker 不公开异常字符串/错误正文。已有 SDK 的错误类别、状态码优先级与禁用隐式重试已回归。ClovaX 公开思考补成已有 reasoning 消息块，字段与 SSE 类型不变。

结论：无新增公共字段/协议枚举、无删除或改名接口、无新增必填参数或数据库迁移；OpenAPI 保持 rc.52 的 151 操作 / 113 路径 / 302 Schema。本批没有针对既有有效 HTTP 请求的破坏性变更。新类型不能降级到仍标记其为 pending 的版本后继续恢复执行，应先结束相关任务并恢复旧版可读的模型/默认引用/工作流配置；不可变 SDK 环境不原地覆盖。

Baseten 仅支持明确的 Model APIs/兼容部署基址，ClovaX 仅接入 /v1/openai 路线；NVIDIA 仍为 pending，不视为已安装或可执行。124 个不同定向场景及验证范围见[本批说明](../../history/providers/mistral-baseten-clova.md)。


## 2026-09-14 · rc.52 / I07m3g：NVIDIA 原生接入

chatnvidia 从 pending 变为 available，目录修订 2026-09-14.4；支持 openai_chat，要求明确模型/基址及已安装 sdk_runtime_ref。目录内容和 ETag 更新，客户端应重新读取。原自定义 NVIDIA 兼容端点不会自动迁移，原配置与冻结任务不被回写。

本接入依赖 NVIDIA 1.4.3 的构造钩子，SDK 安装计划及实际运行均拒绝其他版本。只约束新 chatnvidia 类型，其他已支持 SDK 的版本规则不变。没有新增 HTTP 公共字段、协议枚举、路径、必填参数或数据库迁移，OpenAPI 保持 rc.52 的 151/113/302；没有针对既有有效 HTTP 请求的破坏性变更。

新类型使用用户选择，不自动查询或改写模型/端点；仅支持标准 NIM Chat 路线，旧 VLM 资产和 HTTP 202 轮询不启用，重定向不跟随。完整用量不可得时保持 unavailable，不以原生补零冒充真实用量。这些边界、106 个不同定向场景及真实环境限制见[NVIDIA 接入](../../history/providers/nvidia-sdk.md)。

降级到仍将 NVIDIA 标记为 pending 的版本前，应先结束对应活动任务，恢复旧版可读的模型/默认引用及工作流配置；不可变 SDK 环境不原地覆盖。升级 NVIDIA SDK 需要重新审核并更新适配，不能只编辑锁内版本。

## 2026-09-14 · rc.52 / I07m3h：社区 SDK 与 LangChain 0.3

chataimlapi、chatcrusoe、chatfeatherlessai、chatdoubleword 从 pending 变为 available，目录修订 2026-09-14.5。四种接入均使用已有 openai_chat，须先安装完整哈希锁并配置 sdk_runtime_ref；目录内容和 ETag 更新，客户端应重新读取，不硬编码旧数量。

没有新增或删除公共路径、字段、必填参数、协议枚举或数据库迁移，OpenAPI 保持 rc.52 的 151/113/302；本批没有针对既有有效 HTTP 请求的破坏性变更。旧版本兼容仅投影 worker 本次模型输入及内部参数，原始历史、工具调用 ID、API 内容块和冻结配置不被改写，核心环境不降级。

AIMLAPI 不进入原生模拟回复模式；Crusoe 显式基址映射到原生字段；Featherless 使用已核验的 0.3 依赖组合；Doubleword 仅实时 Chat，不启用批处理及隐式凭据文件读取。缺失用量不补零。模型发现沿用现有受控 /models，具体模型能力依用户声明和端点支持。

已有自定义端点不会自动迁移到新类型。降级至仍将这四项标记为 pending 的版本前，应先完成活动任务并恢复旧版可读的模型/默认引用和工作流配置；不可变 SDK 环境不原地替换。154 个不同定向场景与验证边界见[本批接入](../../history/providers/legacy-sdk-adapters.md)。提交：`feat(core): add community providers and legacy SDK compatibility`。

## 2026-09-14 · rc.52 / I07m3i：十种社区 SDK

Hubris、OpenZoo、Brainiall、Duel、NetMind、Neuralwatt、Thalam、GreenNode、EmpirioLabs、Telnyx 的既有目录 ID 从 pending 变为 available，目录修订 2026-09-14.6，现为 45 available / 38 pending。均沿用 openai_chat；需先显式安装对应完整锁并配置 sdk_runtime_ref，目录 ETag 改变，客户端应重新读取。

没有新增/删除/改名公共路径、字段、必填参数、协议枚举或数据库迁移；OpenAPI 保持 rc.52 的 151/113/302。本批没有针对既有有效 HTTP 请求的破坏性变更。原自定义协议配置与冻结 Run 不自动转换为新类型，也不因原生 SDK 默认值改写模型、地址或权限。

Duel/NetMind 使用独立 LangChain 0.3 环境，Telnyx 的 OpenAI 1.x 限制通过独立锁处理，不降级核心。旧消息投影仅应用于实际旧框架调用，不修改持久历史。公开 reasoning 仍使用现有内容块，没有新 SSE 类型。

启用这些新类型后，降级至仍将其标记为 pending 的旧版本前，须结束活动任务并恢复旧版可读的 Provider、模型/默认引用和工作流配置；不可变 SDK 环境不原地覆盖。完整依赖体积、实际 SDK 与模拟 HTTP 验证及未完成范围见[十种接入说明](../../history/providers/expanded-community-sdk.md)。提交：`feat(core): add ten native community SDK providers`。

## 2026-09-14 · rc.52 / I07m3j：Apertis、Nova 与 Sarvam

apertis、chatamazonnova、chatsarvam 从 pending 变为 available，目录修订 2026-09-14.7，48 available / 35 pending。均使用已有 openai_chat 枚举并要求已安装 sdk_runtime_ref；目录 ETag 更新，客户端应重新读取。

无新增/删除/改名 HTTP 路径、字段、必填参数、协议枚举或数据库迁移；OpenAPI 仍为 rc.52 的 151/113/302。本批没有针对既有有效 HTTP 请求的破坏性变更。

- 新 chatsarvam 的 base_url 是服务根，SDK 附加 /v1/chat/completions；核心每请求设置 api-subscription-key，模型发现使用 /v1/models 和同一认证。旧自定义 Sarvam/OpenAI 配置不自动迁移，不自动修改其基址或协议认证。
- Apertis 和 Sarvam 的私有类型兼容要求固定集成包及底层 SDK 版本，安装计划/运行时均拒绝其他版本。只约束新类型；已有 SDK 的锁和配置规则不变。
- Nova 使用 Nova API key，未增加 AWS 身份配置或 Bedrock 路线；系统工具未启用。原始历史不改写，公开思考沿用已有 reasoning 内容块。
- 本批客户端只结算完整一致的提供方用量，重复记录只记一次；部分或冲突数据通过已有 unavailable 语义表达，不增加预算或字段。模型流固定身份冲突明确失败，不拼接虚假的名称。

降级到仍将这些类型标为 pending 的版本前，应结束活动任务，恢复旧版可读的 Provider、模型/默认引用和工作流配置；不可变 SDK 环境不原地覆盖。SDK、模型发现和真实环境限制见[本批说明](../../history/providers/native-client-sdk.md)。提交：`feat(core): add Apertis Nova and Sarvam native clients`。

## rc.52 → rc.53：Azure OpenAI 部署配置（I07m2c）

2026-09-14。既有有效 Provider 请求不新增必填字段，不删除或改名路径/协议值。新 Azure 内置类型由 pending 改为 available；设计规范新增 AzureOpenAIOptions，合计 303 Schema，151 操作/113 路径不变。

| 受影响内容 | 新行为 | 客户端迁移与限制 |
|---|---|---|
| ProviderDefinition.azure_openai | 可选对象；仅 integration_id=azurechatopenai 时必填，其他类型不得填写非空对象 | 旧 Provider 省略/null 后仍不序列化此字段，旧激活摘要保持原样；严格按 rc.52 校验新 Azure Provider 的客户端会拒绝该字段，须升级至 rc.53 类型 |
| AzureOpenAIOptions.api_version | 显式有效日期版本或日期-preview，没有默认/自动版本回退 | base_url 填资源根/代理前缀；model_profiles[].name 填部署名；不要把现代 /openai/v1 端点复制到此类型 |
| workspace 配置与冻结目标 | API 版本变化纳入目标身份；外部编辑后 activation_required，重新激活不会把旧绑定映射到新版本 | 新 Azure 功能的授权边界；启用更新后的配置并创建新的执行轮次，不能依赖修改配置使旧 Run/Job 偷换目标 |
| POST /providers/{provider_id}/models/discover | 对 Azure 类型明确 422 model_capability_unsupported；管理端发现未实现 | 手动创建模型声明，GET models 读回声明部署；此类型此前不可执行，没有削弱旧发现请求 |
| 目录内容/ETag | 49 available / 34 pending，修订 2026-09-14.8 | 目录状态是动态数据；刷新缓存，不能假设固定数量等于接口协议 |

本次没有数据库迁移，不回写旧自定义 Azure/OpenAI 兼容配置，也不改变独立 embedding_profile 的路由/凭据语义。配置导出可以包含新 Azure 字段，接收端须升级；退回 rc.52 或更早实现前，须移除新 Azure Provider 配置并处理引用它的会话/在途执行，不能只删除 azure_openai 后保留新 integration_id。新核心客户端不需要 sdk_runtime_ref 或安装额外 SDK。

验证：119 个不同定向场景分批通过，覆盖旧序列化/激活、条件配置、版本变更权限、真实 LangChain Agent、HTTP 对话/测试/发现及既有 Provider/embedding 回归；两份 OpenAPI、303 Schema 和方法/路径/operationId 对齐。实现和认证边界见[Azure 接入](../../history/providers/azure-openai.md)。

## 2026-09-14 · SDK 目标机器解析（I07m3b1，API 仍为 rc.53）

无 HTTP 或数据格式破坏性变更。新增 CLI `provider-runtime resolve <integration_id|plan.json> --output <new-plan.json>`；validate/install 的参数、退出码和成功 JSON 的 action/sdk_runtime_ref 保持原有含义，新操作产生既有 SDKRuntimePlan 格式。输出文件必须不存在；resolve 必须指定 --output，其他操作不得带该参数。通用失败诊断文字扩展为包含解析失败，脚本应使用退出码而非匹配整段 stderr。解析成功不表示已安装或跨平台验收通过，见[使用与边界](../../history/providers/sdk-resolution.md)。

## 2026-09-14 · ModelScope 原生接入（I07m3k，API 仍为 rc.53）

没有 HTTP 字段/路径/协议或数据库格式变化。ModelScopeChatEndpoint 由 pending 变为 available，目录 package 从初始记录的 langchain-modelscope 修正为实际发行包 langchain-modelscope-integration，修订 2026-09-14.9；稳定 integration_id 不变。客户端应以最新目录 package/constraints 为准，不根据旧包名安装。

新类型要求不可变 SDK 引用、集成及辅助 SDK 的已核验版本，导入和运行都使用受控聊天入口。目标机器 resolve 明确请求强制辅助包，避免上游漏报依赖。旧自定义协议和其他内置配置不自动转换；退回不支持此类型的服务前须处理其配置/会话/运行引用。实际安装与 18 个专项场景结果见[接入说明](../../history/providers/modelscope-sdk.md)。

## rc.53 → rc.54：1Claw Shroud 类型化认证（I07m2d）

新增 ShroudOptions 及 ProviderDefinition 可选 shroud 字段；既有有效 Provider 不增加必填参数，151 操作/113 路径和协议枚举不变，设计模型变为 304 个。新 1claw 类型必须设置 Agent ID 和显式上游，credential_ref 表示 Shroud Agent API Key；不得把上游厂商 key 填作 Agent key，也不得设置 SDK 环境引用。专用路由/认证头由服务派发时覆盖，不能通过 SDK 请求头绕过冻结配置。

旧类型省略/null 时不输出新字段，旧序列化和激活摘要不变；严格按 rc.53 的 additionalProperties=false 校验新 Shroud 资源会失败，使用新功能前须更新客户端类型。新对象随导出配置保存，旧服务不支持；回滚前须处理 1Claw 配置、会话和在途引用。没有数据库迁移，不回写旧自定义协议配置。Agent/上游变更后需重新激活，新绑定可用时旧绑定仍拒绝。

目录修订 2026-09-14.10，51 available / 32 pending；目录 ETag 是动态内容，不属于固定数量契约。65 个不同配置/原生客户端/HTTP/旧兼容场景通过，具体前置条件与在线验证限制见[Shroud 接入](../../history/providers/shroud-provider.md)。

## 2026-09-14 · Interfaze 原生接入（I07m3l，API 仍为 rc.54）

没有公共 HTTP 字段/路径/协议或数据库迁移变化。ChatInterfaze 从 pending 变为 available，要求安装完整 SDK 锁并指定 sdk_runtime_ref；目录修订 2026-09-14.11，52 available / 31 pending。公开 reasoning 投影与响应 precontext 保留不改变原始历史或此前上下文注入记录；降级前须处理新类型配置/会话/运行引用，不自动改用其他 Provider。17 个专项结果与真实环境限制见[接入说明](../../history/providers/interfaze-sdk.md)。

## I07m3m：Writer 与 Yutori 原生接入

API 仍为 rc.54、151 操作/113 路径/304 Schema，无新增字段、协议值、数据库迁移或已有配置迁移要求。已有 integration_id 的两个 pending 条目转为 available，目录修订 2026-09-14.12、ETag 更新；严格依赖状态快照的客户端应刷新目录。使用这两项须安装完整 SDK 锁并配置 sdk_runtime_ref；降级到旧版本无法执行。Writer 模型发现使用其原生 GET /v1/models 响应，不套用 OpenAI 的 data 集合；请求/响应仍为已有发现 Job/DiscoveredModel 契约。接入和验证见[说明](../../history/providers/writer-yutori-sdk.md)。

## I07m3n：Hugging Face 原生远端推理

API 保持 rc.54、151/113/304；没有新字段、协议或数据库迁移。chathuggingface 从 pending 转为 available，目录修订 2026-09-15.1、ETag 更新；使用时安装指定 SDK 并填写 sdk_runtime_ref，旧服务版本无法执行。结构化输出遵循 HF 原生 json_object/value 格式，实际推理端点需支持；不改变已配置的其他 Provider。详见[接入说明](../../history/providers/huggingface-sdk.md)。

## I07m3o：LiteLLM 原生 Chat

API 保持 rc.54、151/113/304，无新字段、协议值或数据库迁移。chatlitellm 由 pending 转为 available，目录修订 2026-09-15.2；客户端刷新目录缓存后需安装 SDK 并设置 sdk_runtime_ref。此路线只使用明确的 Chat 端点；库会改写的保留模型前缀明确拒绝，不静默改名或切换 Responses。旧版本无法执行此接入，其他 Provider 不受影响。详见[说明](../../history/providers/litellm-sdk.md)。

## rc.54 → rc.55：Cohere 原生协议枚举（I07m3p）

ProviderProtocol 新增 cohere_chat，涉及 ProviderDefinition.protocol、ProviderIntegration.supported_protocols 和 default_base_urls 的键。151 操作/113 路径/304 Schema 数量不变；现有五种协议值继续有效，前三种自定义协议原配置不需迁移，无数据库迁移。

**严格封闭枚举客户端必须更新类型。** 新目录即使在没有配置 Cohere 时也会返回 cohere_chat，旧客户端可能在 GET /provider-integrations 或单项读取时解析失败；先按 rc.55 重新生成或扩展协议类型与端点映射键，再升级服务。目录修订 2026-09-15.3，ETag 随内容更新，不能固定缓存旧状态。

新协议必须选择 integration_id=chatcohere 和已安装 sdk_runtime_ref；不允许省略类型后将任意端点冒充 Cohere 原生 SDK。base_url 为明确服务根；思考强度只支持 none/enabled，其他值在 HTTP 前拒绝，不映射虚构预算。Cohere 列表仅填实际模型名称，不把 context_length 当最大输入 token。其余 API 的请求/响应结构沿用现有契约。

降级到 rc.54 服务前须处理 Cohere Provider、会话、运行及导出配置引用；旧版本不能读取新协议配置或执行它，不自动转成 OpenAI Chat。固定 SDK 与验证范围见[接入说明](../../history/providers/cohere-sdk.md)。

## I07m3r：AI21 原生接入

API 保持 rc.55、151 操作/113 路径/304 Schema，无新字段、协议值或数据库迁移。chatai21 从 pending 转为 available，目录修订 2026-09-15.4、ETag 更新。使用时需安装完整 SDK 锁并提供 sdk_runtime_ref；旧版本无法执行该条目，降级前处理相应 Provider、会话与运行引用，不自动改用其他接入。现有自定义配置保持原意，模型能力与端点限制见[接入说明](../../history/providers/ai21-sdk.md)。

## I07m3s：Pipeshift 原生接入

API 保持 rc.55、151 操作/113 路径/304 Schema，无新字段、协议值或数据库迁移。chatpipeshift 从 pending 转为 available，目录修订 2026-09-15.5、ETag 更新。使用时需安装完整 SDK 锁并提供 sdk_runtime_ref；旧版本无法执行该条目，降级前处理相应 Provider、会话与运行引用，不自动改用其他接入。现有自定义配置保持原意，模型能力与端点限制见[接入说明](../../history/providers/pipeshift-sdk.md)。

## rc.55 → rc.56：Cloudflare 账号配置（I07m2e）

新增 CloudflareOptions 及 ProviderDefinition.cloudflare。chatcloudflareworkersai 必须指定账号 ID、sdk_runtime_ref 和 openai_chat；其他类型不得填写非空 cloudflare。base_url 为明确 API 根，账号字段决定根下的路径，不允许把 SDK 的固定账号/端点当作默认值。

现有 Provider 省略/null 时不序列化新字段，旧激活摘要保持不变；没有数据库迁移。严格使用 rc.55 的 additionalProperties=false 客户端在读取带 Cloudflare 配置的 Provider 或列表时会拒绝新字段，使用前须按 rc.56 更新类型和校验。151 操作/113 路径不变，模型从 304 增至 305；六种协议值不变。

账号变更要求重新激活，旧运行仍绑定旧账号，不能在新账号激活后悄悄改变请求目标。降级到旧服务前须处理 Cloudflare Provider、会话/运行和导出配置引用；旧服务不能解析新对象，不自动转成自定义 Chat。

目录修订 2026-09-15.6，60 available / 23 pending，ETag 更新。100 个不同定向场景通过，实际账号/平台限制见[接入说明](../../history/providers/cloudflare-sdk.md)。

## I07h2：Cloudflare 官方模型发现

API 仍为 rc.56、151 操作/113 路径/305 Schema，无结构或数据库变更。Cloudflare 的 models/discover 由此前固定 422 改为正常接受 202 Job；客户端应按原有发现流程轮询 Job 后刷新列表，不能继续把该类型标为永久不支持。错误封装、模型列表和缓存结构不变；目录修订 2026-09-15.7，ETag 更新，数量不变。返回模型名称不等于自动生成可执行 Profile，详见[说明](../../history/core-service/features/cloudflare-discovery.md)。

## I07m3t：DigitalOcean Gradient 原生接入

API 保持 rc.56、151 操作/113 路径/305 Schema，无新字段、协议值或数据库迁移。chatgradient 从 pending 转为 available，目录修订 2026-09-15.8、ETag 更新。使用时需安装完整 SDK 锁并提供 sdk_runtime_ref；旧版本无法执行该条目，降级前处理相应 Provider、会话与运行引用，不自动改用其他接入。现有自定义配置保持原意，模型能力与端点限制见[接入说明](../../history/providers/gradient-sdk.md)。

I07m3t 同时修复原生流错误的可观察行为：AI21、Cloudflare、Gradient 的部分 HTTP 200 错误帧或无有效 Chat 响应的流，原先可能被当作空成功，现在明确失败；Pipeshift 相关回归保持正确拒绝。客户端应按已有 Attempt/Run 状态和错误处理流程显示失败，不能把空文本视为成功信号。不新增错误资源或 Schema，也不回写历史成功记录；触发条件、先失败后修复的测试及范围见[阶段说明](../../history/providers/gradient-sdk.md)。


## 2026-09-15：AlephantAI 接入（兼容新增）

目录修订 2026-09-15.9；chatalephantai 从 pending 变为 available，支持 openai_chat 和 sdk_runtime_ref。无新增路径、字段、默认权限或数据迁移；API 保持 rc.56。必须安装显式 SDK 环境并配置端点和凭据；模型能力由用户声明与端点决定。


## 2026-09-15：KServe 与 Parallel 原生接入（兼容新增）

复用固定原生请求构造与受控 OpenAI SSE 解析，完整保留图片、工具、公开 reasoning、原始用量和 Parallel 来源信息。KServe 固定 openai_chat 并使用根下 /v1，不自动探测或回落张量协议；Parallel 端点可能忽略参数，不承诺服务端硬上限。

新增可用目录条目，未新增 API 字段、路径、默认权限或数据迁移，API 保持 rc.56。


## 2026-09-15：PredictionGuard 原生参数与完整流式接入（兼容新增）

保留 ChatPredictionGuard 原生模型类与参数构造，复用受控 OpenAI 兼容传输补齐上游图片、工具和用量缺口。输出上限映射 max_completion_tokens，禁止构造时探测和 SDK 图片下载，官方 /models 可读；未新增 API 字段。

新增可用目录条目，未新增 API 字段、路径、默认权限或数据迁移，API 保持 rc.56。


## 2026-09-15：Xinference 远端原生客户端接入（兼容新增）

使用固定 xinference-client 原生 Chat handle 与 SSE 解码，明确 model UID、服务根和受控 HTTP，不构造集群发现客户端。49 包锁只安装客户端，不安装服务器/权重。复现并修复未读错误响应覆盖 HTTP 分类，7 项错误边界单独复验通过。

新增可用目录条目，未新增 API 字段、路径、默认权限或数据迁移，API 保持 rc.56。


## 2026-09-16：Diffbot RAG Chat 原生接入（兼容新增）

保留 ChatDiffbot 与固定原生 RAG payload 构造，受控兼容客户端补齐模型选择、结构化消息和完整流投影。默认根来自已安装 diffbot-python 常量，不开启知识图谱/抓取管理 API。实际模型能力与端点支持仍须在线核实。

新增可用目录条目，未新增 API 字段、路径、默认权限或数据迁移，API 保持 rc.56。


## 2026-09-16：SeekrFlow 原生请求与模型列表（兼容新增）

使用固定 seekrai 的请求构造和 SSE 行解析，修正旧 LangChain 输入与工具/图片丢失路径。核心按原生契约发送原始 Authorization key；聊天 /inference/chat/completions，列表 /flow/pt-models，禁止管理写入。61 包锁已安装，实际账号能力仍需验收。

新增可用目录条目，未新增 API 字段、路径、默认权限或数据迁移，API 保持 rc.56。


## 2026-09-16：依赖安装工具链（无业务 API 破坏性变更）

2026-09-16 I27d：固定 pip 26.2.1，通过 --python 管理不含 pip 的独立环境，修复版本式 extras 的安装失败。37 项定向验证、真实本地 wheel 安装及实际 SDK 依赖解析通过；其余核心锁定包版本未改变。

不改变 HTTP/JSON 契约或 SDK 引用。核心依赖增加固定 pip，SDK 新环境不再附带 Python 自带的旧 pip；开发源码更新须同步依赖。详见[安装工具链](../../history/providers/installer-toolchain.md)。


## 2026-09-16：Azure AI 当前原生类接入（兼容新增）

目录历史类名在固定发行包中映射到 AzureAIOpenAIApiChatModel；使用当前官方 OpenAI API 类、明确资源端点和受控客户端，不依赖已退役 Inference SDK。72 包锁已安装，普通和结构化流均保留原始用量；自动 Entra 获取/刷新与项目管理仍未接入。

新增可用目录条目，未新增 API 字段、路径、默认权限或数据迁移，API 保持 rc.56。


## 2026-09-16：Databricks 明确端点原生接入（兼容新增）

使用 ChatDatabricks 的原生输入构造和受控 OpenAI 客户端，model 指定实际 serving endpoint，base_url 明确给出工作区 serving-endpoints 根。保留标准消息、公开 custom_outputs 和原始用量；不初始化默认 WorkspaceClient 或自动 OAuth/网关切换。155 包完整锁已安装。

新增可用目录条目，未新增 API 字段、路径、默认权限或数据迁移，API 保持 rc.56。


## 2026-09-16：Abso 明确双模型路由（兼容新增）

保留原生消息转换，接通明确 fast_model/slow_model、受控异步完整响应、图片/工具/思考/结构化输入和原始用量。40 包完整锁已安装；新增路由参与项目激活和运行冻结。

API rc.57 新增 AbsoOptions 与可选 ProviderDefinition.abso，Schema 305 → 306；151 个操作、113 条路径及协议枚举不变。旧 Provider 省略新字段后的序列化和激活摘要保持不变。严格拒绝额外字段的客户端，在使用 ChatAbso 或读取其配置之前，必须重新生成/更新类型，接受 abso.fast_model 和 abso.slow_model。该配置只允许用于 ChatAbso，并要求两个非空名称。修改任一候选需重新激活项目 Provider；没有数据库迁移或默认权限变化。


## 2026-09-16：Contextual 原生 Generate 接入（兼容新增）

接通原生异步 Generate、系统指令/完整历史、完整响应及未知用量；41 包完整锁已安装。官方接口与用户声明的扩展能力分开说明，模型发现明确返回不支持。

API rc.58 的 ProviderProtocol 新增 contextual_generate，包括 ProviderDefinition、内置目录 supported_protocols/default_base_urls。151 操作/113 路径/306 Schema 不变。严格枚举客户端必须更新协议类型后再读取新目录或创建该 Provider；旧请求与序列化不变，无数据库迁移。Contextual 的模型发现请求返回 422 model_capability_unsupported，应显式配置模型 Profile，不能重试期待一个空成功列表。


## 2026-09-16：RunPod 原生队列端点接入（兼容新增）

接通原生输入构造、一次提交/同任务轮询、完整结果投影与核心取消；41 包完整锁已安装。未知用量不按字符估算，未确认远端取消记录诊断；真实 Worker 能力由用户配置。

API rc.59 的 ProviderProtocol 新增 runpod_jobs，包括配置、目录协议数组与默认端点映射。严格枚举客户端必须升级生成代码；旧请求/序列化不变，151 操作/113 路径/306 Schema 不变，无数据库迁移。RunPod Profile.name 是部署 endpoint ID，允许 1–200 个字母、数字、下划线和连字符；客户端使用新类型时按此校验，不把任意模型名当作端点 ID。模型发现返回 422 model_capability_unsupported，改用显式 Profile 配置。


## 2026-09-16：Kinetica 原生 SQLAssist 接入（兼容新增）

复用原生消息转换和双层 SQLAssist 响应封装，明确端点/Bearer 凭据；52 包完整锁已安装。不隐式读取数据库 context 或执行 SQL，未知用量不补零，扩展能力按实际服务器声明。

API rc.60 的 ProviderProtocol 增加 kinetica_sql，影响配置、目录协议数组及默认端点映射的枚举类型。严格客户端必须更新生成代码后再读取新目录或配置该接入。151 操作/113 路径/306 Schema 不变，旧请求和序列化不变，无数据库迁移。Kinetica 模型发现返回 422 model_capability_unsupported，用户显式配置 Profile；该生成接口不会自动执行 SQL。


## 2026-09-16：Vertex Gemini/Anthropic 明确云目标接入（兼容新增）

接通两个原生入口、项目/区域/API 版本冻结与受控 Bearer、思考签名/公开思考/实际用量；两份 72 包完整锁已安装。Gemini 不删除思考签名，Anthropic 使用原生标准块转换；自动 ADC 和管理目录仍独立待办。

API rc.61 新增 VertexOptions、ProviderDefinition.vertex，以及 google_vertex/anthropic_vertex 协议枚举。151 操作/113 路径不变，Schema 306 → 307。严格字段和枚举客户端必须更新生成代码，再读取新目录/配置新 Provider。VertexOptions.project/location 必填，api_version 为 v1（默认）或 v1beta1；模型名必须为单个 publisher model ID。修改云目标使工作区激活失效，旧运行保留原目标。旧类型省略新字段后的序列化和激活摘要不变，无数据库迁移。当前仅推理 token，不隐式获取 ADC 或管理模型目录。


## 2026-09-16：Bedrock 原生 Converse 接入（兼容新增）

接通原生 Converse 消息/Schema 与 Boto 二进制事件流，受控 API Key、明确区域、ARN/基础模型提示；46 包完整锁已安装。不隐式创建管理客户端，不按未知模型名降级为非流式，自动 AWS 身份仍独立待办。

API rc.62 新增 BedrockOptions、ProviderDefinition.bedrock 与 bedrock_converse 协议。151 操作/113 路径不变，Schema 307 → 308。严格字段/枚举客户端应更新类型后再读取目录或使用新 Provider。bedrock.region 必填；可选 base_model_id 是不透明 profile 的基础模型提示，随目标冻结和激活。模型 ID/ARN 不允许路径跳转或查询参数。旧类型省略新字段后的序列化和激活摘要不变，无数据库迁移。模型发现返回 422 model_capability_unsupported，当前使用 Bedrock API Key。


## 2026-09-16：SDK 锁格式 1.1（CLI 扩展）

新增显式 source_builds 和 build_requirements，仅 1.1 锁使用；默认 1.0 的序列化、引用和 CLI JSON 输出不变。旧版核心无法读取 1.1，迁移步骤是先升级 CoreService，再执行 provider-runtime validate/resolve/install。使用 1.1 的 CLI 结果附带 source_builds，严格结果解析器须允许此字段。没有 HTTP API 字段、路径或数据库变化，仍为 rc.62、151 操作/113 路径/308 Schema。详见[源码构建](../../history/core-service/features/source-builds.md)。


## 2026-09-16：Watsonx 配置与协议（严格客户端需更新）

API rc.63 新增 WatsonxOptions、ProviderDefinition.watsonx 和 watsonx_chat 协议枚举。Schema 308 → 309，151 操作/113 路径不变。严格字段/枚举客户端需重新生成后读取目录或使用新接入。旧配置省略新字段保持序列化与激活摘要兼容，无数据库迁移。

Watsonx 必须配置日期版本与项目或空间；IAM API Key 和已有 Bearer 明确区分。基础模型支持目录发现，部署 ID 手动配置。SDK 依赖首次使用 1.1 源码锁，旧 CLI 应升级到支持 source_builds/build_requirements 的版本再安装，不得删除锁字段绕过验证。


## 2026-09-16：OCI 选项与协议（严格客户端需更新）

API rc.64 新增 OCIOptions、ProviderDefinition.oci、oci_chat 与 oci_deployment 枚举；Schema 309 → 310，151 操作/113 路径不变。严格字段/枚举客户端须重新生成；旧配置省略新字段时保持序列化与激活摘要兼容，无数据库迁移。

OCI 必须配置 compartment 和明确认证模式；API Key/安全令牌使用 JSON 凭据，外部 profile 必须显式给出配置文件。部署 base_url 为不含 /predict 的部署根，route 固定为 chat completions，不能通过 SDK 改写。模型发现不隐式获得控制平面权限，返回 422 并要求配置模型 ID。详见[OCI 接入](../../history/providers/oci-sdk.md)。


## 2026-09-16：Apple 本机协议与 URI（严格客户端需更新）

API rc.65 新增 apple_foundation 协议。该 Provider 的 base_url 使用 local://apple-foundation-models，模型名为 system、凭据为空。客户端若将全部端点强制校验为 HTTP(S)，需对本机协议增加分支；严格枚举客户端须重新生成。远程 Provider 仍限定 HTTP(S)。151 操作/113 路径/310 Schema 不变，无数据库迁移。

Mac 原生运行与依赖安装待实机验收，不以 Windows 的适配层测试替代。能力和验收步骤见[Apple 接入](../../history/providers/apple-sdk.md)。


## 2026-09-16：包装型 Provider 与冻结依赖（严格客户端需更新）

API rc.66 新增 KalibrOptions、SpendGuardOptions、ProviderDefinition.kalibr/spendguard、kalibr_router/spendguard 协议；Schema 310 → 312，151 操作/113 路径不变。SpendGuard 使用 local://spendguard，不能用通用 HTTP(S) 端点校验器拒绝该本地协议。严格字段/枚举客户端须重新生成；旧远程 Provider 不变。

运行/Job 的内部 ModelBinding 增加可省略的 dependencies，用于冻结底层模型；旧快照缺失该字段时按空集合读取，无数据库迁移。OpenAPI YAML 的 ProviderDefinition 与 Provider 选项拆入 provider-definition.yaml/provider-options.yaml，分发 YAML 契约时须同时包含；单文件 openapi.json 仍可使用。

详见[包装型 Provider](../../history/providers/model-wrappers.md)。目录完成不代表外部 Sidecar 或 Mac 已验收，也不代表最终发布检查完成。


## 2026-09-16：云身份及配置路径（含收紧变更）

API rc.67 新增 CloudIdentityOptions、ProviderDefinition.cloud_identity；Schema 312 → 313，151 操作/113 路径不变。严格字段客户端需更新。未选择云身份的既有 Provider 保持原认证行为，无数据库迁移。

OCI 的 config_file 不再接受普通相对路径，以免重启后服务工作目录变化指向不同身份文件。升级前把该路径改成原文件的绝对路径或 ~/ 路径；新 cloud_identity 的 config_path/credentials_path 同样遵守此约定。

云身份模式必须匹配 Provider；仅密钥型模式使用 credential_ref，profile/ADC/CLI/托管身份模式不能混用它。AzureChatOpenAI 必须另选已安装的 Azure 身份 SDK 引用。详情及模式表见[云身份](../../history/providers/cloud-identity.md)。


## 2026-09-16 CE03：运行快照版本 34

HTTP 请求/响应结构不变，新增可扩展诊断字段。新 Run 冻结内部 file_tool_version=34；已有 <=33 的 Run 不加入项目简报。旧核心程序不识别 34，不应直接打开增强版创建了新 Run 的数据库；回滚使用升级前备份。提示规范仍随 AgentDefinition 冻结，显式自定义提示词保留覆盖权。


## 2026-09-16 CE04：内置 Skill 的目录行为

新安装 GET /api/v1/skills 不再默认为空，增加五项 builtin 资源；结构及原路径不变。按资源 ID 或名称处理目录，不应假设第一项为用户来源或删除一个自定义 Skill 后目录必为空。内置定义只读，enabled 仍可 PATCH，用户/项目同名覆盖保留。旧 Run 继续使用接受时冻结的 Skill 集合。


## rc.67 → rc.68：首条消息创建会话

**破坏性变更。旧的空会话创建方式已移除，没有兼容别名。** 用户明确要求只保留通过首条消息创建会话；候选阶段在 `/api/v1` 内替换此契约，客户端须同步升级。

| 位置 | 旧行为 | rc.68 行为 / 迁移要求 |
|---|---|---|
| POST sessions | SessionCreate，title 可自填 | SessionFromMessage，input 必填、title 禁止；旧正文返回 422 |
| operationId | createSession | createSessionFromMessage；重新生成 SDK |
| 201 响应 | 直接返回 Session | 返回 `{session,run,title_usage}`；ID/标题从 session 读取 |
| 首条消息 | 创建后再 POST turns | 创建时一并提交，使用响应 run 订阅；重复发送会形成额外一轮 |
| 模型依赖 | 创建无需模型调用 | 须有可用模型；标题调用上限 60 秒，失败不保存会话/Run |
| 首条图片 | 创建后绑定会话上传 | 先上传 Artifact，不传 session_id，再引用 artifact_id |
| 幂等 | 空会话创建结果 | 成功后重放 SessionStarted；新版动作不要复用已用于旧正文的键 |
| 评测工具 | 创建后核验副本再派发 | 校验源任务后一次创建；不能再保证副本核验早于模型执行 |

标题复用 LangChain 原生调用、结构化输出、Provider 适配和并发控制，不新增收费端点。title_usage 与 Run 用量独立，未知值不填零。提交前中断可能留下远端已计费请求，但不会留下半个业务会话；只有已持久化接受结果能保证同键重放不重复调用。响应不确定时用相同键和正文重试，勿换键。

现存会话 GET/PATCH、后续 turns、历史导入和分叉保持各自用途；内部种子不对 HTTP 暴露。无数据库迁移。**本次仅修改 CoreService；StudioClient 及其他客户端的旧两步调用必须迁移后使用。** 已发布 rc2 产物不会因源码修改而更新。


## rc.68 → rc.69：首轮优先与异步标题

**行为兼容性变更，客户端须更新。** POST sessions 的输入、201 状态及 session/run 包装保留；旧空会话和自填 title 仍拒绝。

| 位置 | rc.68 | rc.69 / 迁移要求 |
|---|---|---|
| 创建延迟 | 等待标题模型完成后才创建首轮 | 接受首轮和持久标题 Job 后立即返回 |
| session.title | 模型生成的最终标题 | 首先为临时摘要；GET session 获取后台发布后的标题 |
| title_job_id | 不存在 | 新接受响应提供 ID；旧幂等缓存可能缺失 |
| title_usage | 同步最终用量 | 新接受结果为 unavailable/null，最终值在 Job.result.usage |
| 标题失败 | 创建整体失败 | 仅标题 Job failed，保留临时标题与首轮；可显式 resume Job |
| Job.kind / JobResult | 无标题类别 | 新增 session_title / SessionTitleJobResult；严格枚举客户端更新类型 |
| 事件监听 | 主任务结束即可停止 | 标题可能在 run.finished 后发布；继续观察 Job/会话 configuration.changed，或轮询 Job |

标题 Job 等首轮离开 queued/running/cancelling 后才领取；等待不占 worker/模型额度。正式标题发布与 Job 成功在同一事务中完成。用户手动改名始终优先，包括改名后又恢复相同文本。幂等重放保持原接受快照，不能用它代替读取最新 Session。重启恢复和 Job 显式重试沿用现有入口，远端模型计费不承诺恰好一次；没有数据库迁移。

本次仅修改 CoreService。客户端应使用 title_job_id 获取最终标题状态/用量；历史 rc.68 重放无该字段时，保留旧结果含义。评测工具记录该 ID，不阻塞主任务评分等待标题。

可通过新增只读 API `GET /sessions/{session_id}/title-job` 找回标题任务，无需依赖创建响应或尚未过期的 SSE；历史会话没有此任务时返回 404。


## rc.69 → rc.70：工作区与会话生命周期

新增 `DELETE /workspaces/{id}`、`DELETE /sessions/{id}`（均含 /api/v1 前缀）；前者级联逻辑删除会话，后者返回 202 清理 Job。旧会话创建方式不变，本次没有删除既有入口。

兼容影响：Workspace/Session 新增归档/删除/清理字段；WorkspacePatch.name 由必填改为可选，要求 name/archived 至少一个。Job.kind/JobResult 新增 session_delete，严格枚举或拒绝未知响应字段的客户端须按 rc.70 更新生成类型。154 操作、114 路径、316 Schema。

启用删除后：普通列表不再包含删除记录，直接访问/继续执行返回 404；维护客户端用 deleted=true 获得最新元数据。删除使服务内已有分页快照失效，旧游标返回 410，需要重新列举；相关旧创建等幂等响应也返回 410，不能用旧键重新创建已删除资源。DELETE 自身保留原幂等回执。共享消息的 GET 返回可访问引用所保留的最新版本，原会话私有后续版本清理后不会继续返回；会话树从可访问子树起始。

持久层升级至 0034_resource_lifecycle，升级前自动备份。旧记录默认未删除；同一路径只对未删除工作区保持唯一。旧服务不认识删除状态，不能直接降级打开这个数据库；需恢复旧版兼容备份。会话物理清理不可通过 PATCH 撤销，备份和已发布 Gist 不随之删除。详细范围见[生命周期说明](../../history/core-service/features/resource-lifecycle.md)。

## rc.70 → rc.71：意图分类默认输出预算

`PipelineSettings.intent_max_output_tokens` 默认值由 512 修正为 4096，解决部分 Provider 将推理计入输出额度后，尚未返回结构化 JSON 就耗尽旧默认预算的问题。64–4096 取值范围、字段类型、全部 HTTP/SSE 形状及 154 操作/114 路径/316 Schema 数量不变；无需数据库迁移。

兼容与迁移边界：

- 仅在配置中省略此值的新 Run 使用新默认，实际请求仍取意图预算与该候选模型 `max_output_tokens` 的较小值。
- 用户/项目显式配置（包括 512）原样保留，不自动回写配置文件，不增加单次请求以外的重试预算。
- 已接受 Run 的完整冻结配置不修改；恢复同一个 Run 仍使用旧值。需要采用新默认时，在升级后的服务创建新一轮；不要把恢复旧 Run 误认为重新解析配置。
- 省略该字段的新请求可能允许更多输出 token，实际用量仍按 Provider 回报记录；有固定预算要求的调用方可继续显式设置较低值。
- 客户端已有字段和有效请求保持兼容。重新生成契约可同步默认值与源文件摘要，无需添加私有服务调用或客户端业务判断；以服务端公开错误和阶段结果为准。

本次仅修正默认值，不承诺任何 Provider 在 4096 token 内一定返回合法结果；缺少结构化响应继续失败，不能自动放宽权限或绕过分类。实现与验证见[意图与规划路由](../../history/core-service/features/conversation-pipeline.md)及[实施记录](../../history/core-service/implementation.md)。

## rc.71 → rc.72：意图阶段可选输出额度

`PipelineSettings.intent_max_output_tokens` 由 integer/默认4096/64–4096 改为 integer|null/默认null/正整数。未配置或显式null继承当前候选模型 max_output_tokens；显式正整数仍与模型上限取小。严格非空类型客户端必须重新生成契约；服务设置可以用 null 清除显式额度。公开路由和 Schema 数量不变，无数据库迁移。

历史接受的 Run 保留冻结的旧数值；不回写用户配置、不提高模型自身上限、不重试用户任务。不额外限额可能允许更长的推理与输出，有成本目标时应显式配置意图预算或独立轻量意图模型。结构化结果校验仍须通过。

同时修正路由行为：needs_plan=false 的 code_change 不再因 complexity 非 simple 强制重走规划；真实 intent=plan 和 needs_plan=true 路由保留。此修复不扩大文件或 Shell 权限。

## rc.72 → rc.73：直接工作区

新会话与分叉直接使用注册工作区原目录，不再准备独立工作树。WorkingCopy新增storage_mode，缺省managed兼容历史记录，新会话为workspace；同一工作区Run排队，删除会话保留原文件。直接工作区的ChangeSet apply返回409；分叉file_snapshot_ref必须为null，非空历史文件恢复请求返回422。操作数154、路径114、Schema316不变，无数据库迁移。客户端应移除新会话应用按钮，保留历史恢复入口，不能从kind=worktree推断detached。完整语义与旧数据迁移见[实施说明](../../history/core-service/workspace-tool-evolution.md)。


## rc.73 → rc.74：会话权限即时生效

新增 `SessionFromMessage.permission_level`（默认 workspace_full）、Session 响应字段及 SessionPatch 同名非空字段。三个值保持 workspace_readonly/workspace_full/full。PATCH 仍要求 If-Match；运行中可改，不等待下一轮，不改变其他会话。客户端需要更新严格字段校验器，并将权限入口放到当前会话。

会话已选择权限时，旧 service/workspace 权限不再是运行权限上限。内置 Build、Tester、DevOps 使用会话授权，full 允许本机 Shell 直接执行；Plan、工具声明、委派文件范围、Git/网络专用审批与未知效果核对继续适用。旧冻结快照不被重写；迁移与即时生效边界见[会话权限](../../history/core-service/workspace-tool-evolution.md)。导入会话使用独立只读权限，新分叉复制父会话当前等级。

数据库迁移0035后不能直接用旧服务打开数据库，回滚需恢复升级前的已验证备份。仍是154操作、114路径、316 Schema。验证问题新增可选 x-zeek-decision schema 扩展，旧客户端仍可提交文本答案。

## rc.75 → rc.76：工作区目录状态与重新关联

新增两个公开操作与 WorkspaceAvailability、WorkspaceReassociate 两个模型，共156操作／116路径／318模型。旧资源响应结构保持原样，无数据库迁移。使用新版客户端须同步升级服务；旧服务不支持状态检查时显示状态未知，客户端不在本机推断目录被删除。

物理目录失效保留历史，首次消息在创建会话之前返回409，既有会话新轮次同样拒绝。重新关联要求If-Match与幂等键，成功保留工作区身份、更新所有未删除会话版本并发布配置事件；调用方收到412必须重新读取并确认。活动或未知操作返回409，目录文件不自动搬迁。ZeekAgent内显式删除工作区的级联规则不变。详见[工作区目录状态](../../../implementation/core-service/workspace-availability.md)。

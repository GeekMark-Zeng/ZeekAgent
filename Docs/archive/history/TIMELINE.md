---
status: historical
reviewed: 2026-10-28
---

# 从最初设计到当前实现的演进时间线

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../design/architecture/agent-execution.md)为准。

本页连接需求、讨论、用户选择和实施证据。日期来自各文档的阶段记录；多轮工作可能在一次提交中汇总，提交日期不能反推每轮讨论时间。历史“当前/已实现/待确认”只属于对应阶段，今日行为看[当前决策](../design/decisions/current-decisions.md)、[总体架构](../design/architecture/system.md)和[能力清单](../overview/current-capabilities.md)。

## 2026-09-04：原始蓝图

[功能设计蓝图](../design/requirements/pre-design.md)提出对话/工作流、Agent、Provider、会话树、记忆、Skill、MCP、Plugin、权限、工具、持久化与恢复。原V1/V2意图完整保留；[稳定需求覆盖](../design/requirements/requirements-coverage.md)用Rxx标识追踪，后续阶段变化通过用户决定修订，不暗改原始需求。

## 2026-09-06至09-07：架构闭合与实施授权

[原D01–D74决策](../design/decisions/original-decisions.md)记录本机统一服务、权限/隔离、LangGraph/LangChain本体、SQLite、模型、Skill/MCP、分叉和恢复，以及后续接口/记忆/工作副本/审核细节。09-06用户授权开始核心服务实现；初始架构中的“等待确认”因此成为历史状态。

保留材料：[最初架构](design/architecture-design.md)、[运行语义](design/api-runtime-contract.md)、[存储/工作流规格](design/storage-workflow-contract.md)、[初始技术选择](design/technical-stack-initial.md)。其中工作副本审核、pin和Alembic后来被替代，不能从原稿推定仍存在。

服务建立HTTP/SSE、稳定资源/请求身份、原生模型与回执、持久问题/审批/运行恢复、记忆来源及逐项功能。实施顺序、提交和阶段结果见[服务实施记录](core-service/implementation.md)，范围/环境不足见[验收台账](../verification/core-service/acceptance-ledger.md)。

## 2026-09-12至09-13：客户端与模型接入深化

用户授权生产Tauri客户端；React交互通过Rust原生桥接，HTTP/SSE与文件传输由Rust完成。主题、布局、品牌和真实功能逐步落地，见[客户端实施和验收记录](studio-client/implementation.md)、[视觉记录](studio-client/visual-acceptance.md)、[当前客户端架构](../design/architecture/studio-client.md)。

09-13新增模型接入及思考强度需求，扩展Provider/官方SDK与实际能力映射。具体SDK安装/构造证据保留在[完整索引](../../INDEX.md)的history/providers分类及[Provider证据](../reference/providers/provider-native-evidence.md)；适配已接入不代表每个真实账号和远程模型均已验收。

## 2026-09-19：跨项目维护基线

[维护盘点](maintenance/2026-09-19-maintenance-baseline.md)记录两端功能、故障证据和接口/构建依赖；[262个提交历史索引](maintenance/2026-09-19-commit-index.md)是截至该日期的固定快照，不冒充当前仓库所有后续提交。记录保留原数字与HEAD，供定位改动原因。

## 2026-10-11：49分钟任务分析与协作设计

网页小游戏耗时一小时及随后约49分钟案例推动对模型往返、重复读写、验证和结构化报告的调查。实际模型/工具时长、Markdown报告失败、批量编辑/证据复用和验证约束汇总于[效率沿革](core-service/build-efficiency.md)；没有用删除必要验证换取速度，也没有把机制验证冒充真实固定提速。

用户先讨论多个开发角色，后选择一个通用developer方向；强调不是所有任务适合多Agent、上下文不能污染、分工/文件要隔离。确认整个任务固定文件归属与动态协调，形成[协作详细讨论](../design/discussions/developer-collaboration.md)。

模式讨论从严格单Agent的DeepBuild扩展为借鉴Deep Agents、由主Agent持续写入和只读专家按需协作；UltraBuild侧重独立并行开发。相关比较与取舍保留在[Deep Agents评估](../design/discussions/deepagents-evaluation.md)，采用现有LangGraph/LangChain，没有直接替换成Deep Agents SDK。

## 2026-10-11至10-12：两种模式、任务边界与安全交接

[模式实施沿革](core-service/build-mode-evolution.md)按v39/v40保留首版、修订及当时验证：从会话级归属/永久接管等早期行为，改成独立development任务、跨Run归属与主Agent临时执行；当前任务可在安全边界切换，不丢进度、不重复副作用，切回UltraBuild允许原task_id恢复。

用户继续简化交互：仅保留当前模式入口；不单选下一个任务模式；新会话默认DeepBuild，UI后来命名Build，内部代号不变。子Agent容量只保留一个设置，当前默认5；全服务10模型请求是另一个作用域的容量。今日权威规则见[当前模式设计](../design/architecture/build-modes.md)，旧版本表述只作为历史。

## 2026-10-12：服务托管异步子Agent

v41完整异步生命周期把子任务交给服务调度器：持久句柄、动态依赖/验收、定向消息、安全边界上下文投递、内部等待/自动唤醒、worker许可与恢复屏障。完成或阻塞先处理，无关任务继续；同步和异步根据是否存在可重叠工作选择。

保留图、测试/安装包身份和未覆盖范围见[模式沿革的v41部分](core-service/build-mode-evolution.md)。当前仍不包含远程多机共享任务队列；真实模型端到端性能需相同条件测量。

## 2026-10-12：发布前清理、数据处置和存储去重

用户明确应用未发布、不维护历史软件格式。移除旧内置Build入口、双子Agent限制、工具版本路由、Alembic升级链、旧私有副本恢复/apply及其他退役格式，见[清理阶段记录](core-service/features/pre-release-cleanup.md)、[清理复审](../verification/shared/2026-10-12-cleanup.md)。

旧开发数据库导致内置服务启动失败，先按授权保留目录并恢复干净环境；用户随后明确不保留旧数据，删除原保留目录和备份。事故、清理授权及空间来源见[启动和清理记录](../verification/shared/2026-10-12-service-startup.md)，不构成产品自动删用户数据行为。

相同流式实验确认累计全文和搜索重复保存放大空间后，改为滚动持久最新状态、保护必要版本、搜索不存正文副本。current-2的原字节/耗时与恢复/分叉/回放验证保留在[存储实验](../implementation/core-service/stream-storage.md)；今日current-3与固定消息移除见[上下文与存储](../implementation/core-service/context-and-storage.md)，不把原实验日期/格式改成最新版本。

同日用户要求microVM后续必须支持，现阶段暂缓；[路线图](../roadmap/microvm-sandbox.md)保留本地分发方向、候选/工期建议、未定选型和将来验收要求，当前尚未启动实施。

## 2026-10-13：界面、命令、Provider与源码整理

会话工具信息折叠、轨迹替代原输出、Agent归属跟随会话选择、技能标签实际加载、固定消息与独立执行详情/Agent任务面板清理等交互迭代，集中见[客户端实施记录](studio-client/implementation.md)和[面板与轨迹](../../implementation/studio-client/panels-and-trace.md)。详细日期以各阶段条目为准。

主Agent在子任务期间的有限快照命令、精确文件写回、PowerShell启动预检/直接程序调用及UltraBuild主动委派优化见[并行命令说明](../implementation/core-service/concurrent-commands.md)。PowerShell映射盘限制仍有明确边界，不宣称修复上游Shell自身。

Provider诊断处理缺失凭据和模型/协议失败，管理入口简化编辑/删除依赖；具体经过见[客户端实施记录](studio-client/implementation.md)，当前运行机制见[Provider运行](../../implementation/core-service/provider-runtime.md)。

CoreService源码从src/zeekagent扁平化到src，通过构建映射保留逻辑包名；导入、轮子/源码包、资源与Sidecar验证保持记录，当前结构见[项目目录](../../overview/project-structure.md)。本轮集中所有正式文档到根Docs，补充当前/历史/未来状态、合并重复专题并建立[完整索引](../../INDEX.md)；归档不删除原设计过程。目录迁移、逐篇去向、内容校正、本轮验证及发现的现存契约差异见[整理报告](../verification/documentation-consolidation.md)。

## 2026-10-13：UltraBuild 质量与效率优化

按用户授权优化现有多 Agent 执行：就绪任务按依赖优先级和等待顺序调度，交付按条件结构化，必需检查由服务端约束；复用严格匹配的已验收子任务回执，降低上下文、格式修复、私有读取和快照比较的重复开销。同步修复子任务 SSE 的三类载荷契约，发布 rc.82 文档和客户端生成类型。

本批保留任务内归属、模式交接、断点恢复和独立验收；实际实现、相同夹具数字、原生环境失败及尚未实现项目见[优化验证记录](../verification/core-service/ultrabuild-optimization-2026-10-13.md)。没有用确定性投影字节减少来替代真实小游戏耗时对照。

## 2026-10-16：架构协作与模块验证流水线

用户提出模块开发完成后立即验证，并与后续独立开发交错进行；随后补充 architect 必须明确并行串行、依赖调用以及小局部、大局部和整体覆盖，同时避免过度设计。先形成[讨论决策](../design/discussions/ultrabuild-module-verification.md)，用户确认后才进入代码实施。

实施增加固定模块交付、独立检查调度、版本化证据、原负责人修复和任务级预算，复用既有 LangGraph、持久子任务与文件隔离。真实图与确定性模型替身覆盖交错执行、三级门禁和 Build 安全续检；当前能力及真实模型尚未量化的性能边界见[模块验证实现](../implementation/core-service/module-verification.md)。

## 2026-10-17：协作配置参数说明与错误反馈

针对真实调用把命令工具的 `input_paths: ["."]` 写入模块合同，补全明确文件、覆盖 ID、原负责人和已接受输入的说明及完整示例。路径错误精确定位，覆盖缺项集中反馈；模型纠正后沿用原运行继续，未降低文件归属和隔离要求。当前规则见[模块配置指南](../implementation/core-service/module-verification.md#配置参数与有效示例)，测试与限制见[修复验收](../verification/core-service/module-configuration-2026-10-17.md)。

同日进一步复查全工具，发现原始 Schema 示例不能保证保留到 LangChain 实际绑定工具；统一注册层补齐有效调用示例和字段级校验反馈，报告格式修复沿用有界重试。动态 MCP／工作流不猜测业务参数。复查同时记录回答提问后任务约束拦住恢复的独立问题，见[全工具复查记录](../verification/core-service/tool-contracts-2026-10-17.md)。

同日随后按用户授权修复 MCP／工作流回答后的恢复入口：先解析待定约束，再继续原工具；解析使用独立原生任务，避免改变原工作流命名空间或消费原回答。原 8 项失败与新增边界验证通过，当前机制见[任务约束](../implementation/core-service/task-constraints.md#提问后的原工具恢复)，构建和启动证据见[恢复验收](../verification/core-service/tool-resume-2026-10-17.md)。

## 2026-10-17：验证调度与 Agent 步数预算隔离

实际小游戏任务在子审查失败后已进入主 Agent 策略调整，却因继承验证调度的 100 步限制而再次中止。按用户授权拆分调度与执行预算，保留有界重试和防循环保护；触发兜底时保存检查点并明确返回原因，主运行暂停、子 Agent 返回上层。客户端新增暂停原因与继续入口，恢复核对原进度及回执。规则见[执行预算](../implementation/core-service/agent-execution.md#执行步数预算与可恢复保护)，验收见[修复记录](../verification/core-service/graph-step-budgets-2026-10-17.md)。

## 2026-10-17：异步验证恢复与固定快照边界

2026-10-17 同一任务继续后暴露了独立的异步恢复问题：验证任务被手动恢复到旧快照，一个检查结束唤醒主图时，另一活动检查又被错误纳入开发验收门禁。已区分实施验收与流水线检查，使恢复进入原内部检查点，并明确服务检查只能由流水线安排新快照复验。详见[异步验证恢复记录](../verification/core-service/verification-resume-boundary-2026-10-17.md)。

## 2026-10-17：UltraBuild 协作路线与审查效率

2026-10-17 随后对累计活动 3 小时 6 分钟的小游戏任务进行全链路分析，确认没有启用 architect／developer／模块流水线，最后额外审查 54 分钟且没有交付。按用户授权补齐协作路线准入、正式复验单一入口、固定快照差异及审查收敛保护。时间表、问题分类、实现与验证见[耗时分析记录](../verification/core-service/ultrabuild-duration-2026-10-17.md)。

## 2026-10-17：协作路线按并行收益选择

实际新任务被判为 moderate，主 Agent 的 simple_unit 申请遭拒，暴露“复杂度不简单就必须协作”的过强约束。按用户确认，改为有证据的 direct／modules 自主选择、依据不足才咨询 architect，保留文件归属、隔离及验证规则。具体行为与本轮验证见[路线收益评估验收](../verification/core-service/collaboration-benefit-2026-10-17.md)。

## 2026-10-17：开发子任务恢复与明确结束指令

实际任务暴露绝对路径与私有读取协议不一致、DSML 混入参数导致空报告、合同条件互相冲突，以及用户选择“1. 就此结束，如实记录未完成的平台检查”仍继续协调的问题。修复区分执行参数纠正和报告格式修复，提供原文合同阻塞、路径安全别名、结构化上层错误，并支持带编号的明确结束决定。当前规则见[执行与收尾](../implementation/core-service/agent-execution.md#开发子任务参数恢复合同澄清与用户收尾)，证据见[本轮验收](../verification/core-service/developer-recovery-stop-2026-10-17.md)。

## 2026-10-17：候选变更与集中落盘讨论，待确认

用户提出 developer 生成变更、主 Agent 协调正式落盘，以减少共享工作区并发写入复杂度并保留并行速度。[前期草案](../design/discussions/developer-candidate-publication.md)区分私有候选开发、固定变更集、服务端集中应用，明确并行验证、冲突、逐项回执、未知结果核对和性能测量。后续讨论确认总复杂度和速度收益尚未证明，该草案保留为技术推演，不再独立推进；没有据此修改运行代码、数据或客户端。

## 2026-10-17：重新设计多 Agent Coding 编排，待确认

用户要求重新推导能发挥多 Agent 优势的架构，并整理新架构与现有代码改造方案。[详细方案](../design/discussions/adaptive-coding-orchestration.md)以可验收变更和集成结果为中心，提出按需角色、局部开发闭环、程序执行确定性检查、单一证据与恢复底座，列出源码职责映射、P0–P5 实施顺序、需移除的重复路径及质量／性能验收。当前仅更新文档，尚未授权代码实施。

后续补充明确由主 Agent 下发职责、使用通用工作执行内核，移除 architect、developer、code-reviewer、tester、researcher、devops 六个内置子 Agent。方案第 19–22 节列出具名角色分支、旧委派工具、预绑定字段及代码文件的替换／删除步骤，并覆盖自定义来源、工作流、历史记录、冻结权限和清理验收；没有实际删除源码或用户配置。

## 如何继续追踪

- 看今日规则：先[当前决策](../design/decisions/current-decisions.md)，再[当前实现](../implementation/core-service/agent-execution.md)。
- 看原因与争议：原始需求、Dxx台账、developer/Deep Agents讨论，再按上面的阶段进入实施证据。
- 看真正验证边界：使用[验收导航](../verification/README.md)，历史的测试数、产物哈希和环境限制仅属于原阶段。
- 新功能和事故新增对应实施/验收条目；涉及用户取舍时更新当前决策及关联原材料，不重新编号原Rxx/Dxx。


## 2026-10-16：取消累计运行时限

用户要求长任务不再因为累计耗时自动暂停，保留单次工具超时和有界重试。主 Agent、工作流和后台子任务等待路径删除累计时限，设置和契约同步移除对应字段；删除旧续时持久化后数据库改为 current-6，原开发库未重置。现行规则见[执行边界](../implementation/core-service/agent-execution.md#运行时长与防失控边界)，客户端验证见[实施记录](studio-client/implementation.md#2026-10-16移除累计运行时限设置)。

## 2026-10-18：通用工作 Agent 与集中发布落地

用户批准[以可验收变更为中心的架构](../design/discussions/adaptive-coding-orchestration.md)后，移除六个内置子角色，采用统一通用任务、私有候选、受控发布和 command／worker 检查。保留文件归属、权限与恢复，允许模块验证和开发交错。独立 current-7 profile 启动且原 current-6 数据保留。当前行为见[实现说明](../implementation/core-service/generic-work-agents.md)，343 个服务定向场景、客户端及构建证据和未测范围见[本轮验收](../verification/core-service/generic-work-agents-2026-10-18.md)。

## 2026-10-18：恢复默认开发启动并补齐全量回归

用户随后要求取消专用 profile 启动脚本，不备份旧开发数据，直接将默认开发数据库初始化为 current-7。正常入口恢复使用默认 `core-dev`，测试 profile 仍可按需使用；工作区项目文件不在重置范围。完整清单执行、发现原因、修复、环境条件及重新构建启动证据见[默认 current-7 与全量回归](../verification/core-service/current7-default-full-regression-2026-10-18.md)。

## 2026-10-18：超时暂停提示与接管后输出预算修复

用户要求暂停明确显示模型错误，并排查最近失败。证据区分了请求超时、单次 HTTP 400 与接管后两次协调输出截断；修复本地预算判断、状态原因持久化、恢复阶段诊断和客户端通知。保留 current-7、已有检查点和完成回执；验证与未确认的上游边界见[修复记录](../verification/core-service/pause-diagnostics-output-budget-2026-10-18.md)。

随后用户要求去除协调预算限制。删除协调档位和最近工具组降档逻辑，协调统一沿用正常实施预算，保留模型容量、共享窗口和有界恢复。现行规则见[请求输出预算](../implementation/core-service/context-and-storage.md#请求输出预算)；前述事故记录保留当时的预算及诊断证据。

用户随后要求当前阶段优先验证 Agent 可用性，统一移除应用层 Token 预算并记录旧规则。完整变更覆盖模型请求、思考预留、意图／关系、摘要／分块、提前压缩及记忆注入额度；仅保留真实模型容量和其他资源、执行与恢复保护。旧参数、当前容量计算和未来重新引入条件见[Token 预算移除记录](../implementation/core-service/token-budget-removal.md)。

## 2026-10-18：彻底删除旧 Token 配置字段

删除五个停用配置字段、压缩诊断旧比例及桌面生成契约中的旧结构，API 为 rc.87，冻结配置格式为 current-8。保留真实模型容量与恢复校验；不隐式转换旧检查点或清空默认开发目录。详见[Token 预算移除记录](../implementation/core-service/token-budget-removal.md#配置存储与恢复)。

## 2026-10-18：默认 current-8 空库启动

用户明确“不保留原数据”后，不备份并初始化默认 core-dev 空库；普通入口启动重新构建的客户端，未使用独立 profile。服务和数据库完整性健康，会话、Provider、工作区登记均为空，五个旧字段不再返回。工作区项目文件未修改或删除。详见[授权操作与激活结果](../implementation/core-service/token-budget-removal.md#默认开发空库激活)。

## 2026-10-18：任务候选缓存独立回收

按用户批准的策略增加候选目录后台回收、占用锁、恢复证据校验和无引用字节清理，保留任务／发布回执及 current-8 数据。空间目标只约束可重建缓存，运行中或未知结果继续受保护。详见[候选缓存与存储回收](../../implementation/core-service/task-cache-retention.md)。

## 2026-10-18：内置服务商能力组合与 SDK 全面复核

用户授权补齐所有内置服务商的能力组合、升级 SDK、完善验证和错误反馈。覆盖 83 项内置接入策略并刷新 70 份 SDK 锁，明确原生 Schema、强制工具选择和本地 JSON 校验的边界，补齐真实工具续轮探针及安全错误。保留原检查点框架版本、不可变 SDK 身份和 current-8 数据，旧任务不静默切换 SDK 或自动重放。4,977 项当前清单的逐项合并结果为 4,969 通过、8 项环境跳过；DeepSeek 默认及 high 思考实际验收通过，正常客户端构建启动并通过数据与源码一致性核对。完整版本、真实验收局限和恢复规则见[Provider 能力组合](../../implementation/core-service/provider-capability-compatibility.md)。

## 2026-10-18：补齐混合推理／工具流的完整投影链路

后续真实任务暴露 SDK 思考块与工具块的 v3 索引重用，投影冲突及清理错误最终表现为「仍有活动尝试」。修复本地身份映射、独立尝试收尾和原始原因保留，新增真实 SDK 完整图回归；152 项定向测试及真实 DeepSeek high 常量工具验收通过。重新构建普通客户端，启动恢复收敛遗留记录，原图进度不变、未自动续跑。详见[流式故障与修复证据](../verification/core-service/sdk-stream-finalization-2026-10-18.md)。

## 2026-10-18：持续输出误杀、工作者 SDK 组合与全链路回归

后续请求在持续输出时被本地 SDK 120 秒累计时限中止。改为无响应超时，修复工作者 JSON-object 与执行工具同时绑定、业务语义修复、收尾／恢复竞争、数据库写者顺序及子目录空快照等问题。最终 5,003 项服务清单合并为 4,995 通过、8 环境跳过；前端 689、Rust 桌面 35、实际服务集成 14 及 Sidecar 4 项通过。默认 current-8 普通客户端重建启动，原失败任务与检查点指纹不变。详细事故链、真实多 Agent 编码与未覆盖范围见[完整复核记录](../verification/core-service/runtime-audit-2026-10-18.md)。

## 2026-10-25：设置导航与外观完善

设置分类从顶部迁入固定展开的侧栏，并加入中英文内容搜索、默认跟随系统主题、居中正文和列表滚动条间距。32 项定向验证、一次完整前端套件及真实 Electron Computer Use 窄窗／宽屏验收通过；服务与工作区文件未变。当前行为及证据见[设置导航](../../implementation/studio-client/settings-navigation.md)与[真实界面验收](../verification/studio-client/settings-navigation-2026-10-25.md)。

## 2026-10-25：统一会话搜索与可调字号

侧栏保留单一搜索入口，专用弹窗按会话合并标题和内容命中，移除旧通用参数表单入口及内联筛选。整体文字支持连续字号，设置搜索框按滚动槽位对齐。全量前端 831 项及后续局部回归通过；Computer Use 验证正常客户端的搜索、连续字号、重启保存及最大字号窄窗，修复连接行溢出后重新构建启动，见[实施与验证记录](../verification/studio-client/search-typography-2026-10-25.md)。

## 2026-10-25：设置留白与欢迎区细化

字号按用户补充要求改为整数像素，设置分类留白对称，欢迎区居中并移除重复的目录按钮。41 项定向验证、类型检查、构建及 Computer Use 通过，正常客户端保持运行。见[验收记录](../verification/studio-client/ui-refinements-2026-10-25.md)。

## 2026-10-25：欢迎品牌与入口外观

统一侧栏工作区和新会话入口圆角，放大欢迎 Logo 并增加尊重系统减少动态效果的呼吸动画；修正中文全角标点造成的视觉中轴偏差。21 项相关回归、类型、构建及中英文／双主题 Computer Use 检查通过，详见[补充验收](../verification/studio-client/ui-refinements-2026-10-25.md#后续统一圆角与欢迎品牌视觉对齐)。

## 2026-10-25：仓库级 Electron 调试

根 `.vscode/` 配置现有 Electron main/renderer 调试和可选 Python external 服务，补齐运行时准备、带源码映射的宿主构建与 Vite 就绪任务。配置引用、实际构建、开发服务启动和 TypeScript 源码映射验证通过；VS Code 图形界面 F5 尚未实测。使用方式与微软 Python 扩展说明见[开发指南](../../guides/studio-development.md#vs-code-调试)，本次不改产品逻辑。

## 2026-10-25：代码行宽整理

在用户级 AGENTS.md 写入尽量 120 列的要求，对扫描发现的 42 个文件作纯格式整理，消除 256 行超宽写法，保留程序结构、字面量与生成一致性。共 101 项相关测试通过、1 项按环境跳过，构建和真实客户端启动检查通过，不运行无关全量套件，见[验证记录](../verification/studio-client/source-line-width-2026-10-25.md)。

## 2026-10-25：修复 VS Code 开发白屏

真实 Electron 开发回归确认 React 内联初始化与 CSP 冲突。将 HTML 注入前置，交由 Vite 内置外部模块代理，保留安全策略和既有启动配置。真实渲染、沙箱／无 Node 及 11 项边界回归通过，生产构建通过，详见[开发入口验证](../verification/studio-client/vscode-development-startup-2026-10-25.md)。

## 2026-10-25：Git 与最近任务双来源变更

变更面板接入工作区 Git 状态和会话最近一次运行的确认回执，提供文件统计、差异和历史快照。保留隔离与未知效果边界，不修改数据库格式。受影响回归、契约、构建及真实客户端验收通过；补齐 Git 本地规则和界面加载竞态，见[验收记录](../verification/studio-client/change-views-2026-10-25.md)。

## 2026-10-26：变更文件树与窗口布局

两个来源统一为只含变更文件的目录树和 Diff；最近任务跳过无净变化运行。通过原生文件通知与正式账本事件更新视图，移除焦点／显隐驱动的多余读取。窗口控件近正方形，标题下移，服务连接状态进入底栏。回归先红后绿，相关服务测试、完整前端检查后的定向修正及真实客户端验证完成，未初始化数据库或覆盖 ZeekTest 项目文件，见[本次验收](../verification/studio-client/change-tree-and-window-chrome-2026-10-26.md)。

## 2026-10-26：一体式窗口外壳

顶栏、左侧导航、底部状态栏和右侧细边整合为连续外壳，正文及会话侧栏包在统一大圆角容器内。移除文字品牌和 Explore 卡片，Logo 旁保留侧栏开关，延续原状态信息和交互。41 项定向及完整前端 853 项通过、15 项环境跳过，真实深浅主题、窄窗与最大化验收完成，无服务端改动，见[验收](../verification/studio-client/unified-window-frame-2026-10-26.md)。

## 2026-10-26：输入区指标与导航状态

全局状态栏只保留右侧服务连接，指标迁到输入框下方右侧；子 Agent 只读页沿用原会话窗口和各自速率。语言、主题和设置按钮置底，导航采用留白圆角及实心选中图标。35 项定向测试、完整前端 855 项和真实客户端窄窗／主题／主子归属验收通过，无服务端或数据库变更，见[验收](../verification/studio-client/composer-status-and-rail-2026-10-26.md)。

## 2026-10-26：新建会话默认工作区

新建会话默认使用当前／最近有效工作区，两个入口共用独立草稿身份。工作区行只保留新建、归档／恢复及更多，重命名和删除收进菜单。54 项定向、完整前端 866 项及真实客户端验证通过，未修改服务端、开发数据库或 ZeekTest 文件，见[验收](../verification/studio-client/workspace-session-controls-2026-10-26.md)。

## 2026-10-26：圆角面板标签

对话、工具与子 Agent 页签改为默认融合、悬停圆角描边、选中与内容区连通的外观。仅修改 CSS，保留全部原交互。构建及深浅主题、键盘和窄窗 Computer Use 通过，未重复运行同批完整套件，见[验收](../verification/studio-client/rounded-panel-tabs-2026-10-26.md)。

## 2026-10-26：侧栏与标签细节

精简工作区菜单及侧栏底部说明，区分侧栏色阶，收紧标签上下留白并使用普通箭头；检查器随展开状态切换实心／空心图标，补充会话树用途。45 项定向、完整前端 866 项及真实深浅主题窗口检查通过，见[验收](../verification/studio-client/sidebar-and-tab-details-2026-10-26.md)。

## 2026-10-26：悬浮标签与精简外框

外框与侧栏配色对调，标签选中改为有边框的浅色悬浮圆角卡片、悬停无边框，拖动克隆同步圆角。删除底部服务状态并缩窄底边，故障改用去重 Toast，设置保留诊断与连接管理。38 项定向通过，完整前端及失败文件复验最终 871 项通过、15 项环境跳过；实窗验证连接失败提示并恢复原服务，见[验收](../verification/studio-client/floating-tabs-and-frame-2026-10-26.md)。

## 2026-10-26：工作区侧栏精简

移除会话树入口，主新建按钮改为透明左对齐，统一气泡内加号图标；列表标题改为工作区／Workspaces，删除搜索按钮的快捷键提示，左侧栏开关按可见状态切换实心／空心。48 项定向及完整前端 874 项通过，构建和真实窗口检查通过，见[验收](../verification/studio-client/quiet-workspace-sidebar-2026-10-26.md)。

## 2026-10-26：侧栏品牌与目录入口

删除顶部工作区筛选和路径，改为 ZeekAgent 与图标搜索；文件夹图标移至工作区列表标题右侧。同步取消隐式工作区过滤并清理退役组件，保留目录检查、分页和草稿归属。57 项定向、完整前端 873 项及实窗搜索／原生目录弹窗检查通过，见[验收](../verification/studio-client/sidebar-brand-header-2026-10-26.md)。

## 2026-10-26：侧栏字号与标签栏接缝

放大品牌与工作区名称，收紧新建入口下方留白；停靠根容器与标签栏统一底色并删除失效背景变量，保留原分隔宽度和交互。构建、格式、文档与双主题实窗检查通过，纯样式调整未重复全量，见[验收](../verification/studio-client/sidebar-typography-and-dock-seam-2026-10-26.md)。

## 2026-10-26：去除实际分组间隙

二次反馈确认换底色未消除布局留白。横纵几何测试先红后绿，移除 4 px 分组间隙及对应恢复补偿，保留原生拖拽命中区域与细分隔线。27 项停靠回归、构建及实窗拖拽验收通过，见[二次复核](../verification/studio-client/sidebar-typography-and-dock-seam-2026-10-26.md#接缝二次复核与修正)。

## 2026-10-26：右上角通知队列

Toast 改为右上角最多三条、独立倒计时圆环、浮入与淡出补位，清理旧单条提示。7 项新增回归和完整前端 883 项通过；真实双主题窗口检查发现并修复减少动态效果与计时动画的冲突，保留原连接恢复和开发数据，见[验收](../verification/studio-client/toast-queue-2026-10-26.md)。

## 2026-10-27：屏幕空间菜单

统一四方向与跨应用边界菜单，保留严格沙箱和来源准入；清理原生下拉及旧对齐分支，同时对称侧栏留白并缩小通知关闭圆环。903 项前端回归通过、15 项环境跳过，实窗检查四方向与输入键盘通过，详见[验收](../verification/studio-client/screen-space-menus-2026-10-27.md)。
## 2026-10-27：菜单焦点环修正

菜单显式区分指针与键盘输入，消除鼠标打开后首项自动出现的蓝色轮廓，保留键盘可访问性。16 项定向及构建通过，见[复核](../verification/studio-client/screen-space-menus-2026-10-27.md#菜单蓝色焦点环复核)。

## 2026-10-27：菜单留白与持续高亮

去除自动焦点残留的悬停背景，指针移动后恢复真实悬停反馈；紧凑菜单统一四周 6 px 并清理空滚动槽。20 项定向回归、构建和实窗初始显示复核通过，未重复全量，见[复核](../verification/studio-client/screen-space-menus-2026-10-27.md#菜单留白与持续高亮复核)。

## 2026-10-27：菜单边缘对齐

右向展开对齐按钮左边缘，右侧不足时对齐右边缘，不再叠加按钮宽度与水平间距。31 项菜单定向回归、构建与实窗左右对齐验证通过，未重复全量，见[复核](../verification/studio-client/screen-space-menus-2026-10-27.md#菜单与按钮边缘对齐复核)。

## 2026-10-28：现行文档与归档分离

[文档整理记录](../verification/documentation-refresh-2026-10-28.md)记录旧文章、阶段报告和资源集中归档，以及当前实现语义核对。新的阅读入口为[当前文档](../../START_HERE.md)，现行与归档分别生成目录；原时间线中的设计与测试只代表其形成时点。

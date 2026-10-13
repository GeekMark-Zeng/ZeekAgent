---
status: historical
reviewed: 2026-10-13
---

# 从最初设计到当前实现的演进时间线

本页连接需求、讨论、用户选择和实施证据。日期来自各文档的阶段记录；多轮工作可能在一次提交中汇总，提交日期不能反推每轮讨论时间。历史“当前/已实现/待确认”只属于对应阶段，今日行为看[当前决策](../design/decisions/current-decisions.md)、[总体架构](../design/architecture/system.md)和[能力清单](../overview/current-capabilities.md)。

## 2026-09-04：原始蓝图

[功能设计蓝图](../design/requirements/pre-design.md)提出对话/工作流、Agent、Provider、会话树、记忆、Skill、MCP、Plugin、权限、工具、持久化与恢复。原V1/V2意图完整保留；[稳定需求覆盖](../design/requirements/requirements-coverage.md)用Rxx标识追踪，后续阶段变化通过用户决定修订，不暗改原始需求。

## 2026-09-06至09-07：架构闭合与实施授权

[原D01–D74决策](../design/decisions/original-decisions.md)记录本机统一服务、权限/隔离、LangGraph/LangChain本体、SQLite、模型、Skill/MCP、分叉和恢复，以及后续接口/记忆/工作副本/审核细节。09-06用户授权开始核心服务实现；初始架构中的“等待确认”因此成为历史状态。

保留材料：[最初架构](design/architecture-design.md)、[运行语义](design/api-runtime-contract.md)、[存储/工作流规格](design/storage-workflow-contract.md)、[初始技术选择](design/technical-stack-initial.md)。其中工作副本审核、pin和Alembic后来被替代，不能从原稿推定仍存在。

服务建立HTTP/SSE、稳定资源/请求身份、原生模型与回执、持久问题/审批/运行恢复、记忆来源及逐项功能。实施顺序、提交和阶段结果见[服务实施记录](core-service/implementation.md)，范围/环境不足见[验收台账](../verification/core-service/acceptance-ledger.md)。

## 2026-09-12至09-13：客户端与模型接入深化

用户授权生产Tauri客户端；React交互通过Rust原生桥接，HTTP/SSE与文件传输由Rust完成。主题、布局、品牌和真实功能逐步落地，见[客户端实施和验收记录](studio-client/implementation.md)、[视觉记录](studio-client/visual-acceptance.md)、[当前客户端架构](../design/architecture/studio-client.md)。

09-13新增模型接入及思考强度需求，扩展Provider/官方SDK与实际能力映射。具体SDK安装/构造证据保留在[完整索引](../INDEX.md)的history/providers分类及[Provider证据](../reference/providers/provider-native-evidence.md)；适配已接入不代表每个真实账号和远程模型均已验收。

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

会话工具信息折叠、轨迹替代原输出、Agent归属跟随会话选择、技能标签实际加载、固定消息与独立执行详情/Agent任务面板清理等交互迭代，集中见[客户端实施记录](studio-client/implementation.md)和[面板与轨迹](../implementation/studio-client/panels-and-trace.md)。详细日期以各阶段条目为准。

主Agent在子任务期间的有限快照命令、精确文件写回、PowerShell启动预检/直接程序调用及UltraBuild主动委派优化见[并行命令说明](../implementation/core-service/concurrent-commands.md)。PowerShell映射盘限制仍有明确边界，不宣称修复上游Shell自身。

Provider诊断处理缺失凭据和模型/协议失败，管理入口简化编辑/删除依赖；具体经过见[客户端实施记录](studio-client/implementation.md)，当前运行机制见[Provider运行](../implementation/core-service/provider-runtime.md)。

CoreService源码从src/zeekagent扁平化到src，通过构建映射保留逻辑包名；导入、轮子/源码包、资源与Sidecar验证保持记录，当前结构见[项目目录](../overview/project-structure.md)。本轮集中所有正式文档到根Docs，补充当前/历史/未来状态、合并重复专题并建立[完整索引](../INDEX.md)；归档不删除原设计过程。目录迁移、逐篇去向、内容校正、本轮验证及发现的现存契约差异见[整理报告](../verification/documentation-consolidation.md)。

## 2026-10-13：UltraBuild 质量与效率优化

按用户授权优化现有多 Agent 执行：就绪任务按依赖优先级和等待顺序调度，交付按条件结构化，必需检查由服务端约束；复用严格匹配的已验收子任务回执，降低上下文、格式修复、私有读取和快照比较的重复开销。同步修复子任务 SSE 的三类载荷契约，发布 rc.82 文档和客户端生成类型。

本批保留任务内归属、模式交接、断点恢复和独立验收；实际实现、相同夹具数字、原生环境失败及尚未实现项目见[优化验证记录](../verification/core-service/ultrabuild-optimization-2026-10-13.md)。没有用确定性投影字节减少来替代真实小游戏耗时对照。

## 如何继续追踪

- 看今日规则：先[当前决策](../design/decisions/current-decisions.md)，再[当前实现](../implementation/core-service/agent-execution.md)。
- 看原因与争议：原始需求、Dxx台账、developer/Deep Agents讨论，再按上面的阶段进入实施证据。
- 看真正验证边界：使用[验收导航](../verification/README.md)，历史的测试数、产物哈希和环境限制仅属于原阶段。
- 新功能和事故新增对应实施/验收条目；涉及用户取舍时更新当前决策及关联原材料，不重新编号原Rxx/Dxx。

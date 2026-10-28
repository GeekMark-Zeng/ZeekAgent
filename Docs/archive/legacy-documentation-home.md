---
status: expired
reviewed: 2026-10-17
---

# ZeekAgent 文档中心

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../design/architecture/agent-execution.md)为准。

这里是全项目的正式文档入口。[完整文档目录](../INDEX.md)列出全部文章、状态、核对日期和内容指纹，[目录结构说明](../STRUCTURE.md)规定分类与维护方法。

当前基线：CoreService `0.1.0rc2`；API `1.0.0-rc.87`，163 个操作、123 条路径、342 个模型；数据库 `current-8`。这些数字说明源码及契约版本，不代表所有真实供应商、平台或发布安装包已经全部验收。

## 按目的查找

| 想了解什么 | 首选入口 |
|---|---|
| 当前功能及限制 | [核心能力](overview/current-capabilities.md)、[客户端能力](overview/studio-capabilities.md) |
| 使用桌面应用 | [Studio 使用指南](guides/studio-client.md)、[Provider 与模型](../guides/providers-and-models.md) |
| 启动、开发、构建和故障排查 | [开发运行手册](guides/development.md)、[独立核心服务](../guides/core-service.md) |
| 代码结构与两端协作 | [项目结构](../overview/project-structure.md)、[总体架构](design/architecture/system.md)、[客户端架构](design/architecture/studio-client.md) |
| Build / UltraBuild 的委派、异步和安全切换 | [模式设计](design/architecture/build-modes.md)、[实际执行流程](implementation/core-service/agent-execution.md) |
| UltraBuild 的 architect、模块交付与并行验证 | [当前流水线实现](implementation/core-service/module-verification.md)、[已批准设计决策](design/discussions/ultrabuild-module-verification.md) |
| 多 Agent Coding 新架构与现有代码改造 | [待确认详细方案](design/discussions/adaptive-coding-orchestration.md)，包含通用工作内核、内置子 Agent 与旧代码删除清单、协议替换、集成恢复和分阶段验收；尚未实施 |
| 候选环境与集中落盘的前期推演 | [存储与恢复讨论](design/discussions/developer-candidate-publication.md)，已纳入新架构讨论，不再作为独立实施方案 |
| 文件、命令、沙箱和权限 | [工作区与工具](implementation/core-service/workspace-and-tools.md)、[并行命令](implementation/core-service/concurrent-commands.md) |
| 先讨论再修改及文件范围授权 | [自动任务约束](implementation/core-service/task-constraints.md)、[设计讨论与取舍](design/discussions/task-action-constraints.md) |
| 上下文、存储、历史和恢复 | [上下文与存储](implementation/core-service/context-and-storage.md)、[去重机制与实验](implementation/core-service/stream-storage.md) |
| SDK、凭据和模型故障 | [Provider 运行机制](../implementation/core-service/provider-runtime.md)、[接入证据](reference/providers/provider-native-evidence.md) |
| HTTP / SSE、字段与操作 | [API 使用规则](reference/api/api-reference.md)、[唯一操作目录](../reference/api/operations.md)、[模型字段](../reference/api/api-models.md)、[SSE](../reference/api/api-events.md)、[IPC](../reference/studio-ipc.md) |
| 最初的需求与后来的取舍 | [原始蓝图](design/requirements/pre-design.md)、[原决策台账](design/decisions/original-decisions.md)、[当前决策及替代关系](design/decisions/current-decisions.md) |
| 讨论和实施经过 | [演进时间线](history/TIMELINE.md)、[服务实施记录](history/core-service/implementation.md)、[客户端实施与验收](history/studio-client/implementation.md) |
| UltraBuild 本轮效率优化及实测边界 | [优化验证记录](verification/core-service/ultrabuild-optimization-2026-10-13.md) |
| 验收证据和未验证范围 | [验收导航](verification/README.md)、[Provider 人工矩阵](verification/provider-acceptance.md) |
| 已确认后续必需能力 | [microVM 沙箱路线](roadmap/microvm-sandbox.md) |

## 文档状态

- `current`：维护当前源码、接口或已确认行为；功能变化时修改正文。
- `historical`：原始需求、讨论、阶段实现或当时验证；可能已被后续决定替代，页首明确提示。
- `planned`：已确认未来需求，尚未实现。

`reviewed` 是内容审查日期，不表示当日重新执行了全部真实平台或供应商验证。当前源码、机器契约和维护中的指南优先于历史文字；历史测试数、版本和产物哈希只属于其阶段。

## 从设计到实现

1. [功能蓝图](design/requirements/pre-design.md)与[稳定需求 ID](design/requirements/requirements-coverage.md)。
2. [最初架构](history/design/architecture-design.md)、[运行契约](history/design/api-runtime-contract.md)、[存储契约](history/design/storage-workflow-contract.md)与[决策台账](design/decisions/original-decisions.md)。
3. [developer 协作讨论](design/discussions/developer-collaboration.md)、[Deep Agents 评估](design/discussions/deepagents-evaluation.md)与[最终模式设计](design/architecture/build-modes.md)。
4. [效率优化过程](history/core-service/build-efficiency.md)、[模式实施演进](history/core-service/build-mode-evolution.md)与两端实施记录。
5. [当前能力](overview/current-capabilities.md)、[现行实现](implementation/core-service/agent-execution.md)和[机器 API](../reference/api/openapi/README.md)。

新增或修改文档遵循 [STRUCTURE](../STRUCTURE.md)，完成后生成并检查完整索引。

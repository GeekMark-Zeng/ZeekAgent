---
status: current
reviewed: 2026-12-16
---

# ZeekAgent 当前文档入口

ZeekAgent 由 Electron 桌面客户端和本机 CoreService 组成。普通会话直接交给工作区 Agent。HyperAgent 负责日常交流、分派和跨工作区协调。两条入口共用工作区执行图，用户分别选择标准或极简、普通或 Goal、模型与权限。

| 阅读目的 | 现行文档 |
|---|---|
| 了解已经实现的能力 | [服务与执行能力](overview/current-capabilities.md)、[客户端能力](overview/studio-capabilities.md) |
| 理解系统与前后端边界 | [系统架构](design/architecture/system.md)、[技术栈](design/architecture/technical-stack.md)、[项目结构](overview/project-structure.md) |
| 查找服务端模块、源码位置、依赖和调用链 | [CoreService 架构与通信标准](design/architecture/core-service-modules.md) |
| 理解工作区执行 | [执行与安全](design/architecture/agent-execution.md)、[标准与极简](design/architecture/adaptive-harness.md)、[执行实现](implementation/core-service/single-execution.md)、[可复用 Agent](implementation/core-service/create-zeek-agent.md) |
| 协调多个工作区 | [HyperAgent 架构](design/architecture/hyperagent.md)、[交互设计](design/studio-client/hyperagent-ui.md)、[服务实现](implementation/core-service/hyperagent.md) |
| 理解权限、文件归属、隔离和恢复 | [多 Agent 边界](implementation/core-service/multi-agent-boundaries.md)、[工作区与工具](implementation/core-service/workspace-and-tools.md)、[任务约束](implementation/core-service/task-constraints.md)、[存储与恢复](implementation/core-service/storage-and-recovery.md) |
| 理解浏览器验证与证据复用 | [Playwright SDK / Chromium](implementation/core-service/browser-sdk.md)、[效率机制](implementation/core-service/agent-efficiency.md) |
| 理解上下文、压缩与旧任务恢复 | [上下文窗口](implementation/core-service/conversation-window-and-product-quality.md)、[压缩策略](implementation/core-service/context-compression.md)、[历史检索](implementation/core-service/task-history-recall.md) |
| 使用客户端 | [使用指南](guides/studio-client.md)、[会话与面板](implementation/studio-client/panels-and-trace.md)、[设置导航](implementation/studio-client/settings-navigation.md) |
| 配置服务商与模型 | [配置指南](guides/providers-and-models.md)、[SDK 运行时](implementation/core-service/provider-runtime.md)、[能力组合](implementation/core-service/provider-capability-compatibility.md) |
| 开发、运行与排查 | [客户端开发](guides/studio-development.md)、[独立服务](guides/core-service.md)、[临时产物](guides/development-artifacts.md)、[验证要求](verification/README.md) |
| 对接 API 与桌面桥接 | [API 用法](reference/api/api-reference.md)、[操作目录](reference/api/operations.md)、[字段模型](reference/api/api-models.md)、[SSE](reference/api/api-events.md)、[IPC](reference/studio-ipc.md) |
| 查找文章和维护规则 | [当前目录](INDEX.md)、[目录与状态规则](STRUCTURE.md) |

数据格式、可升级范围和恢复条件以[存储与恢复](implementation/core-service/storage-and-recovery.md)为准。使用命令前先核对服务实际数据目录。

## 如何判断方案是否生效

现行设计解释可以依赖的行为。[路线决策](roadmap/decisions.md)记录从早期设计和实测中核对出的事项及用户取舍，延后与丢弃的增量不进入本轮实现。

历史设计、已完成的迁移计划、日期限定的测试与性能报告均移入[独立归档](archive/INDEX.md)。归档保留当时结论和限制，不混入当前索引，也不代表当前版本仍保留旧功能。原始需求与决策编号仅用于追溯。

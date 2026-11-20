---
status: current
reviewed: 2026-11-20
---

# ZeekAgent 当前文档入口

ZeekAgent 只有一种自适应执行方式。主 Agent 负责理解目标、选择实现与协作策略、集成成果和最终交付；通用工作 Agent 按运行时任务合同取得权限。系统没有产品模式选择或固定的内置开发、审查、测试角色流水线。

| 阅读目的 | 现行文档 |
|---|---|
| 了解已经实现的能力 | [服务与执行能力](overview/current-capabilities.md)、[客户端能力](overview/studio-capabilities.md) |
| 理解系统与前后端边界 | [系统架构](design/architecture/system.md)、[技术栈](design/architecture/technical-stack.md)、[项目结构](overview/project-structure.md) |
| 查找服务端模块、源码位置、依赖和调用链 | [CoreService 架构与通信标准](design/architecture/core-service-modules.md) |
| 理解任务执行、协作与质量门禁 | [执行设计](design/architecture/agent-execution.md)、[执行实现](implementation/core-service/single-execution.md)、[可复用 Agent](implementation/core-service/create-zeek-agent.md) |
| 理解权限、文件归属、隔离和恢复 | [多 Agent 边界](implementation/core-service/multi-agent-boundaries.md)、[工作区与工具](implementation/core-service/workspace-and-tools.md)、[任务约束](implementation/core-service/task-constraints.md)、[存储与恢复](implementation/core-service/storage-and-recovery.md) |
| 理解浏览器验证与证据复用 | [Playwright SDK / Chromium](implementation/core-service/browser-sdk.md)、[效率机制](implementation/core-service/agent-efficiency.md) |
| 理解上下文、压缩与旧任务恢复 | [上下文窗口](implementation/core-service/conversation-window-and-product-quality.md)、[压缩策略](implementation/core-service/context-compression.md)、[历史检索](implementation/core-service/task-history-recall.md) |
| 使用客户端 | [使用指南](guides/studio-client.md)、[会话与面板](implementation/studio-client/panels-and-trace.md)、[设置导航](implementation/studio-client/settings-navigation.md) |
| 配置服务商与模型 | [配置指南](guides/providers-and-models.md)、[SDK 运行时](implementation/core-service/provider-runtime.md)、[能力组合](implementation/core-service/provider-capability-compatibility.md) |
| 开发、运行与排查 | [客户端开发](guides/studio-development.md)、[独立服务](guides/core-service.md)、[临时产物](guides/development-artifacts.md)、[验证要求](verification/README.md) |
| 对接 API 与桌面桥接 | [API 用法](reference/api/api-reference.md)、[操作目录](reference/api/operations.md)、[字段模型](reference/api/api-models.md)、[SSE](reference/api/api-events.md)、[IPC](reference/studio-ipc.md) |
| 查找文章和维护规则 | [当前目录](INDEX.md)、[目录与状态规则](STRUCTURE.md) |

当前源码使用数据库格式 `current-11`。独立服务与桌面客户端的数据目录及启动方式见各自指南；阅读文档不构成清理任何数据的授权。

## 待实施计划

- HyperAgent 在本地协调各工作区 Agent。模块与执行边界见[核心服务设计](design/architecture/hyperagent.md)，协调台交互与 Demo 入口见 [UI 设计](design/studio-client/hyperagent-ui.md)。
- [Electron Chromium 浏览器验证](implementation/core-service/browser-sdk.md)：已实现的预览、后台、人工检查、配对执行与恢复。原方案见[历史计划](archive/design/architecture/electron-chromium-browser-plan-2026-11-02.md)，实际验证范围及待验项见[实施记录](archive/verification/core-service/electron-chromium-2026-11-02.md)。

历史设计、已完成的迁移计划、日期限定的测试与性能报告均移入[独立归档](archive/INDEX.md)。归档保留当时结论和限制，不混入当前索引，也不代表当前版本仍保留旧功能。原始需求与决策编号仅用于追溯。

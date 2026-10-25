---
status: current
reviewed: 2026-10-23
---

# ZeekAgent 当前文档入口

ZeekAgent 采用唯一的自适应执行体系，由主 Agent 根据实际收益组织直接执行、通用工作 Agent、受控集成和质量验证。

| 阅读目的 | 当前入口 |
|---|---|
| 理解执行架构和安全边界 | [执行体系设计](design/architecture/agent-execution.md) |
| 找到代码入口和运行机制 | [执行体系实现](implementation/core-service/single-execution.md) |
| 使用浏览器、减少复验与上下文重复 | [官方 MCP 浏览器](implementation/core-service/browser-mcp.md)、[交付效率机制](implementation/core-service/agent-efficiency.md)、[固定回归与评测](verification/core-service/agent-regression-scenarios.md) |
| 对接会话、运行和设置 | [当前 API 变更](reference/api/single-execution.md)、[机器契约](reference/api/openapi/openapi.json)、[操作目录](reference/api/operations.md)、[字段目录](reference/api/api-models.md) |
| 查看本次验证和数据处理范围 | [实施验收](verification/core-service/single-execution-2026-10-19.md) |
| 查看正常客户端的真实模型小游戏测试 | [实测记录与问题修复](verification/core-service/single-execution-game-2026-10-19.md) |
| 查看正式验收模型耗时及优化对照 | [验收耗时分析](verification/core-service/verification-model-latency-2026-10-19.md) |
| 查看源码复用、默认分页和工具可靠性 | [本轮验证](verification/core-service/source-reuse-pagination-2026-10-19.md) |
| 理解阶段交接、最终交付和恢复去重 | [流程实现](implementation/core-service/single-execution.md#阶段状态与交付门禁)、[验证记录](verification/core-service/workflow-delivery-2026-10-20.md) |
| 理解自主策略、重设计及六个优化评价角度 | [设计边界](design/architecture/agent-execution.md#评价与改进依据)、[实现机制](implementation/core-service/single-execution.md#自主策略和重设计后的验收)、[验证记录](verification/core-service/autonomous-strategy-2026-10-20.md) |
| 对比 Deep Agents 底层机制 | [固定版本源码调查与探针](design/research/deepagents-source-comparison-2026-10-20.md)；历史研究证据，不代表引入 SDK |
| 使用可复用 Agent、动态角色和 workflow 同核执行 | [设计合同](design/architecture/create-zeek-agent.md)、[实际接口与实现](implementation/core-service/create-zeek-agent.md)、[验证记录](verification/core-service/create-zeek-agent-2026-10-20.md) |
| 理解当前上下文窗口、压缩触发和来源恢复 | [设计方案](design/architecture/context-compression-redesign.md)、[增量压缩实现](implementation/core-service/context-compression.md)、[验收记录](verification/core-service/context-compression-2026-10-23.md) |
| 客户端开发与宿主边界 | [Electron 实现](implementation/studio-client/electron-host.md)、[开发指南](guides/studio-development.md)、[IPC](reference/studio-ipc.md) |
| 查看客户端迁移与验收 | [迁移方案](roadmap/studio-electron-typescript-migration.md)、[实测记录与剩余门禁](verification/studio-client/electron-migration-2026-10-25.md) |
| 查找全部现有文档 | [完整索引](INDEX.md) |
| 了解分类和状态 | [目录维护规则](STRUCTURE.md) |
| 追溯最初设计、讨论和决策 | [演进时间线](history/TIMELINE.md)、[原决策台账](design/decisions/original-decisions.md)；遵守各页过期提示 |

`current` 表示维护当前实现，`expired` 表示已被明确替代。旧说明保留原文和当时证据，页首给出替代入口；不能从历史设计推导当前还有被删除的功能。`historical` 是有日期边界的历史记录，`planned` 是尚未完成的未来设计。

完整目录继续按 overview、design、guides、implementation、reference、roadmap、verification 和 history 分类。新设计与源码实现分开，机器字段只维护生成版本，讨论和实验留在原历史位置，避免再复制一套互相冲突的全文。

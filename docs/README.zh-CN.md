---
status: current
reviewed: 2026-12-29
---

# ZeekAgent 手册

[English](README.md) · [项目首页](../README.zh-CN.md) · [完整索引](INDEX.zh-CN.md) · [历史记录](archive/INDEX.zh-CN.md)

**初次使用**　[启动 Studio](../README.zh-CN.md#在-windows-x64-上启动) → [连接模型](guides/providers-and-models.zh-CN.md) → [完成一次只读任务](guides/studio-client.zh-CN.md)

[选模式](#选择执行方式) · [读架构](#理解一次执行) · [用工作台](#使用工作台) · [开发与集成](#开发与集成) · [验证与恢复](#验证与恢复)

## 选择执行方式

| 你希望怎样完成任务 | 选择 | 怎样判断结果 |
| --- | --- | --- |
| 在一个项目中调查、修改，必要时分工 | [标准](architecture/standard.zh-CN.md) | 结合实际操作、风险和要求核验 |
| 指定多项要求并独立复核 | [标准 + Goal](architecture/verification.zh-CN.md) | 逐项核对当前证据与复核结论 |
| 让一个 Agent 自主测试、修复和收尾 | [极简](architecture/minimal.zh-CN.md) | 看实际修改和测试回执，留意未覆盖的场景 |

[比较三条路径](architecture/execution.zh-CN.md) · [在输入框选择](guides/studio-client.zh-CN.md#在发送前选择任务模式)

**涉及多个项目时**，可以先和 [HyperAgent](guides/hyperagent.zh-CN.md) 讨论，再按工作区派工。表中的模式用于接单的工作区 Agent。

## 理解一次执行

| 读到这一步 | 你会弄明白什么 |
| --- | --- |
| [系统架构](architecture/system.zh-CN.md) → [Rust 核心服务](architecture/core-service-rust.zh-CN.md) | Studio 怎样提交消息，服务如何排队、写入和恢复 |
| [执行循环](architecture/execution.zh-CN.md) → [提示词与工具](architecture/model-input.zh-CN.md) | 谁选择下一步，为什么不同的模型请求看到不同的工具 |
| [上下文管理](architecture/context.zh-CN.md) → [长期记忆](architecture/memory.zh-CN.md) | 哪些消息会被保留，窗口满了怎么办，哪些操作另发请求 |
| [权限与隔离](architecture/tools.zh-CN.md) → [执行证据](architecture/evidence.zh-CN.md) | 何时能写文件，命令在哪运行，旧结果能否复用 |
| [跨工作区协调](architecture/coordination.zh-CN.md) → [验收判定](architecture/verification.zh-CN.md) | 谁拥有工单和交接材料，为什么程序通过测试仍可能受阻 |

## 使用工作台

- **查看和调整对话**　[工作区会话](guides/studio-client.zh-CN.md) · [上下文、压缩与清空](guides/context.zh-CN.md) · [协调会话与工单](guides/hyperagent.zh-CN.md)
- **检查本轮改动**　[变更、检查点与重放](guides/review.zh-CN.md) · [连接、等待与故障排查](guides/troubleshooting.zh-CN.md)
- **复用工作方式**　[智能体、技能、MCP 与工作流](guides/automation.zh-CN.md) · [隔离运行 MCP 服务](guides/mcp-container.zh-CN.md)

## 开发与集成

| 任务 | 阅读入口 |
| --- | --- |
| 定位代码并编译 | [仓库地图](overview/project-structure.zh-CN.md) · [桌面开发](guides/studio-development.zh-CN.md) · [单独运行服务](guides/core-service.zh-CN.md) |
| 调用服务或订阅事件 | [HTTP 入门](reference/api/api-reference.zh-CN.md) · [操作](reference/api/operations.zh-CN.md) · [字段](reference/api/api-models.zh-CN.md) · [事件续读](reference/api/api-events.zh-CN.md) |
| 维护边界与契约 | [桌面桥接](reference/studio-ipc.zh-CN.md) · [注册工具](implementation/core-service/tool-contracts.zh-CN.md) · [维护 OpenAPI](reference/api/openapi/README.zh-CN.md) |
| 维护仓库 | [第三方依赖](reference/third-party.zh-CN.md) · [范围决策](roadmap/decisions.zh-CN.md) · [更新双语手册](STRUCTURE.zh-CN.md) |

## 验证与恢复

- [按改动选测试](verification/README.zh-CN.md) · [任务指标](verification/metrics.zh-CN.md) · [复现负载](verification/workloads.zh-CN.md) · [稳定性实测](verification/stability.zh-CN.md)
- **开发任务实测**　[会议室预约](verification/results.zh-CN.md) · [多仓库存首轮](verification/stock.zh-CN.md) → [同模型对照](verification/stock-astra.zh-CN.md) → [Goal 与派工复验](verification/stock-closure.zh-CN.md)
- **运行资料**　[数据和日志位置](guides/development-artifacts.zh-CN.md) · [选择恢复方式](guides/recovery.zh-CN.md) · [原生备份](guides/native-recovery.zh-CN.md)
- **版本切换**　[兼容性记录](verification/rust-port.zh-CN.md) · [发布清单](roadmap/core-service-rust-migration.zh-CN.md) · [旧库只读核对](guides/profile-migration.zh-CN.md) → [正式切换与回退](guides/profile-cutover.zh-CN.md)

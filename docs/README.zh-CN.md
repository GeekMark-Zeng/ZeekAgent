---
status: current
reviewed: 2026-12-22
---

# ZeekAgent 手册

[English](README.md)

[项目首页](../README.zh-CN.md) · [全部页面](INDEX.zh-CN.md) · [验证记录](archive/INDEX.zh-CN.md)

## 使用工作台

| 想解决的问题 | 阅读顺序 |
| --- | --- |
| 怎样打开第一个项目？ | [第一次会话](guides/studio-client.zh-CN.md) → [连接模型](guides/providers-and-models.zh-CN.md) |
| 任务涉及多个项目怎么办？ | [协调多个工作区](guides/hyperagent.zh-CN.md) |
| 想换话题或清空上下文？ | [上下文、记忆与设置](guides/context.zh-CN.md) |
| 如何检查改动和返回之前的状态？ | [审查任务](guides/review.zh-CN.md) |
| 怎样复用相同的审查步骤？ | [智能体、技能、MCP 与工作流](guides/automation.zh-CN.md) |
| 应用为什么一直在等待？ | [故障排查](guides/troubleshooting.zh-CN.md) |

## 开发与维护

- [仓库地图](overview/project-structure.zh-CN.md) → [构建桌面端](guides/studio-development.zh-CN.md)或[单独运行服务](guides/core-service.zh-CN.md)。
- [系统边界](architecture/system.zh-CN.md) → [执行与上下文](architecture/execution.zh-CN.md) → [验收机制](architecture/verification.zh-CN.md)。
- CoreService 2.0 · [Rust 架构设计](architecture/core-service-rust.zh-CN.md) → [分阶段实施、验收与回退](roadmap/core-service-rust-migration.zh-CN.md) → [验证记录](verification/rust-port.zh-CN.md)。
- [存储与恢复](guides/recovery.zh-CN.md) · [开发产物](guides/development-artifacts.zh-CN.md) · [测试矩阵](verification/README.zh-CN.md)。
- [HTTP 接口](reference/api/api-reference.zh-CN.md) · [事件流](reference/api/api-events.zh-CN.md) · [桌面桥接](reference/studio-ipc.zh-CN.md)。
- [路线决策](roadmap/decisions.zh-CN.md) · [第三方依赖](reference/third-party.zh-CN.md) · [维护手册](STRUCTURE.zh-CN.md)。

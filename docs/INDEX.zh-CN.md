---
status: current
reviewed: 2026-12-30
---

# 文档索引

[English](INDEX.md)

[按任务阅读](README.zh-CN.md) · [验证记录](archive/INDEX.zh-CN.md)

运行 `npm run docs:index` 更新目录。末列为规范化换行后的 SHA-256 前缀。

## 入口

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [ZeekAgent 手册](README.zh-CN.md) | 现行 | 2026-12-29 | 2de36655e26e |
| [怎样维护双语手册](STRUCTURE.zh-CN.md) | 现行 | 2026-12-29 | 3b01a137e60a |

## architecture

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [上下文如何进入下一次模型请求](architecture/context.zh-CN.md) | 现行 | 2026-12-29 | 17709ed4c2d4 |
| [HyperAgent 如何派工和接收结果](architecture/coordination.zh-CN.md) | 现行 | 2026-12-29 | 81a0325f9726 |
| [CoreService 的 Rust 架构](architecture/core-service-rust.zh-CN.md) | 现行 | 2026-12-29 | 3969d34892a6 |
| [执行证据、补测与基准复用](architecture/evidence.zh-CN.md) | 现行 | 2026-12-30 | 786d91afdeec |
| [标准、Goal 与极简模式怎样执行](architecture/execution.zh-CN.md) | 现行 | 2026-12-29 | 262e845361e7 |
| [长期记忆怎样跨回合生效](architecture/memory.zh-CN.md) | 现行 | 2026-12-29 | 19f62e7f3faa |
| [极简模式的单 Agent 架构](architecture/minimal.zh-CN.md) | 现行 | 2026-12-30 | d2c9e333e703 |
| [模型每轮收到的提示词与工具](architecture/model-input.zh-CN.md) | 现行 | 2026-12-29 | d5f5eb654546 |
| [标准模式与 Goal 的工作方式](architecture/standard.zh-CN.md) | 现行 | 2026-12-30 | 6b0c5fb3560d |
| [系统架构与阅读路线](architecture/system.zh-CN.md) | 现行 | 2026-12-29 | b3cebb6a3970 |
| [工具权限与隔离](architecture/tools.zh-CN.md) | 现行 | 2026-12-29 | 7d53539819bb |
| [什么结果可以算作通过](architecture/verification.zh-CN.md) | 现行 | 2026-12-29 | 3cf8b7479511 |

## guides

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [复用一套工作步骤](guides/automation.zh-CN.md) | 现行 | 2026-12-29 | 25a88710c500 |
| [查看、压缩或清空会话上下文](guides/context.zh-CN.md) | 现行 | 2026-12-29 | 9fed7949a0dc |
| [单独运行 CoreService](guides/core-service.zh-CN.md) | 现行 | 2026-12-29 | 7df81ddbb5ff |
| [查找数据和日志](guides/development-artifacts.zh-CN.md) | 现行 | 2026-12-29 | de980d7e46bf |
| [协调多个工作区](guides/hyperagent.zh-CN.md) | 现行 | 2026-12-29 | 9b4ceba9831e |
| [在 Linux 镜像中运行隔离的 MCP 服务](guides/mcp-container.zh-CN.md) | 现行 | 2026-12-29 | 2f1867ac67df |
| [备份与恢复原生资料](guides/native-recovery.zh-CN.md) | 现行 | 2026-12-29 | ad079e2acd48 |
| [旧库切换、观察与回退](guides/profile-cutover.zh-CN.md) | 现行 | 2026-12-29 | 0f93b187798e |
| [从旧库导出并只读核对候选库](guides/profile-migration.zh-CN.md) | 现行 | 2026-12-29 | bfcee79a15ae |
| [连接模型](guides/providers-and-models.zh-CN.md) | 现行 | 2026-12-29 | 74dc1757780b |
| [数据保护与恢复](guides/recovery.zh-CN.md) | 现行 | 2026-12-29 | 956623c305dd |
| [审查一次变更](guides/review.zh-CN.md) | 现行 | 2026-12-30 | 0cebedf437c0 |
| [第一次工作区会话](guides/studio-client.zh-CN.md) | 现行 | 2026-12-29 | 55add35dd685 |
| [构建与调试 Studio](guides/studio-development.zh-CN.md) | 现行 | 2026-12-29 | 3e0eb0a68cde |
| [按现象排查启动和任务问题](guides/troubleshooting.zh-CN.md) | 现行 | 2026-12-29 | 641be78836ce |

## implementation/core-service

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [安全地注册工具](implementation/core-service/tool-contracts.zh-CN.md) | 现行 | 2026-12-29 | f8c6877fcc85 |

## overview

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [仓库地图](overview/project-structure.zh-CN.md) | 现行 | 2026-12-29 | 2d480b26e41c |

## reference

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [桌面桥接](reference/studio-ipc.zh-CN.md) | 现行 | 2026-12-29 | cee2dc2efce4 |
| [第三方依赖与分发](reference/third-party.zh-CN.md) | 现行 | 2026-12-29 | 5a5b404cfca6 |

## reference/api

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [订阅事件](reference/api/api-events.zh-CN.md) | 现行 | 2026-12-29 | aef053802666 |
| [字段索引 · 546 个模型](reference/api/api-models.zh-CN.md) | 现行 | 2026-12-29 | 011792a54d30 |
| [CoreService HTTP 接口](reference/api/api-reference.zh-CN.md) | 现行 | 2026-12-29 | f7eeffcf28a2 |
| [HTTP 接口 · 243 个操作 · 196 条路径](reference/api/operations.zh-CN.md) | 现行 | 2026-12-29 | e148cee17e1b |

## reference/api/openapi

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [维护 OpenAPI](reference/api/openapi/README.zh-CN.md) | 现行 | 2026-12-29 | b03501a7473b |

## roadmap

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [发布核对与回退](roadmap/core-service-rust-migration.zh-CN.md) | 现行 | 2026-12-29 | 38ee4f9a136f |
| [路线决策](roadmap/decisions.zh-CN.md) | 现行 | 2026-12-29 | 487cf33ab6a7 |

## verification

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [同一道库存题，标准、Goal 和极简各自做到了什么](verification/harness-runtime.zh-CN.md) | 现行 | 2026-12-30 | 208926a1ce88 |
| [怎样比较两次开发任务](verification/metrics.zh-CN.md) | 现行 | 2026-12-29 | 849fc40ac236 |
| [如何选择验证范围](verification/README.zh-CN.md) | 现行 | 2026-12-30 | ad1919ecfb0d |
| [实测对照 · 会议室预约系统](verification/results.zh-CN.md) | 现行 | 2026-12-29 | 7ec89291a64c |
| [CoreService 兼容性核对记录](verification/rust-port.zh-CN.md) | 现行 | 2026-12-29 | 25a27fe88f37 |
| [Windows 稳定性验证](verification/stability.zh-CN.md) | 现行 | 2026-12-30 | 9c9515124c81 |
| [多仓库存复验 · Astra 两种模式与 Sol 派工](verification/stock-astra.zh-CN.md) | 现行 | 2026-12-29 | 175a5a46c82b |
| [多仓库存复验 · Goal 验收与 Sol 派工](verification/stock-closure.zh-CN.md) | 现行 | 2026-12-30 | 510bc260158c |
| [多仓批次库存系统实测](verification/stock.zh-CN.md) | 现行 | 2026-12-29 | 3e4a22a28b1b |
| [复现 Windows 负载与桌面延迟](verification/workloads.zh-CN.md) | 现行 | 2026-12-30 | 1a8e452286ba |

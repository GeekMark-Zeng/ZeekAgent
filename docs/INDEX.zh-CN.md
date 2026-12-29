---
status: current
reviewed: 2026-12-29
---

# 文档索引

[English](INDEX.md)

[按任务阅读](README.zh-CN.md) · [验证记录](archive/INDEX.zh-CN.md)

运行 `npm run docs:index` 更新目录。末列为规范化换行后的 SHA-256 前缀。

## 入口

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [ZeekAgent 手册](README.zh-CN.md) | 现行 | 2026-12-27 | 81e181a0739d |
| [维护手册](STRUCTURE.zh-CN.md) | 现行 | 2026-12-27 | 2601124a0d7d |

## architecture

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [上下文如何进入下一次模型请求](architecture/context.zh-CN.md) | 现行 | 2026-12-29 | 7939aa051996 |
| [HyperAgent 如何派工和接收结果](architecture/coordination.zh-CN.md) | 现行 | 2026-12-29 | 75319b7966a8 |
| [CoreService 的 Rust 架构](architecture/core-service-rust.zh-CN.md) | 现行 | 2026-12-29 | 3969d34892a6 |
| [执行证据、补测与基准复用](architecture/evidence.zh-CN.md) | 现行 | 2026-12-29 | e543cf7cd467 |
| [标准、Goal 与极简模式怎样执行](architecture/execution.zh-CN.md) | 现行 | 2026-12-29 | 8120c4478082 |
| [极简模式的单 Agent 架构](architecture/minimal.zh-CN.md) | 现行 | 2026-12-29 | be756edd4a42 |
| [模型每轮收到的提示词与工具](architecture/model-input.zh-CN.md) | 现行 | 2026-12-29 | 142a807653ae |
| [标准模式与 Goal 的工作方式](architecture/standard.zh-CN.md) | 现行 | 2026-12-29 | 38c01491aaa1 |
| [系统架构与阅读路线](architecture/system.zh-CN.md) | 现行 | 2026-12-29 | ab3d1e70f5da |
| [工具权限与隔离](architecture/tools.zh-CN.md) | 现行 | 2026-12-29 | 0e83e06c3508 |
| [什么结果可以算作通过](architecture/verification.zh-CN.md) | 现行 | 2026-12-29 | ad863e88484a |

## guides

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [复用一套工作步骤](guides/automation.zh-CN.md) | 现行 | 2026-12-19 | 337141458062 |
| [管理下一轮输入的内容](guides/context.zh-CN.md) | 现行 | 2026-12-27 | 2a2feaa522bd |
| [单独运行 CoreService](guides/core-service.zh-CN.md) | 现行 | 2026-12-27 | 2f1d440f088d |
| [查找数据和日志](guides/development-artifacts.zh-CN.md) | 现行 | 2026-12-26 | 6a5b745a55d3 |
| [协调多个工作区](guides/hyperagent.zh-CN.md) | 现行 | 2026-12-27 | f11097fb9f7b |
| [在 Linux 镜像中运行隔离的 MCP 服务](guides/mcp-container.zh-CN.md) | 现行 | 2026-12-27 | ebb23a4af643 |
| [连接模型](guides/providers-and-models.zh-CN.md) | 现行 | 2026-12-27 | 47bce22c61e3 |
| [数据保护与恢复](guides/recovery.zh-CN.md) | 现行 | 2026-12-27 | a3fe5f3929c9 |
| [审查一次变更](guides/review.zh-CN.md) | 现行 | 2026-12-28 | 40fe75cb378f |
| [第一次工作区会话](guides/studio-client.zh-CN.md) | 现行 | 2026-12-28 | 3b020417d6d2 |
| [构建与调试 Studio](guides/studio-development.zh-CN.md) | 现行 | 2026-12-27 | 5d16379fdf94 |
| [任务卡住时怎么查](guides/troubleshooting.zh-CN.md) | 现行 | 2026-12-28 | eb42aceb0a93 |

## implementation/core-service

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [安全地注册工具](implementation/core-service/tool-contracts.zh-CN.md) | 现行 | 2026-12-27 | 972da8789155 |

## overview

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [仓库地图](overview/project-structure.zh-CN.md) | 现行 | 2026-12-27 | c7614896ceef |

## reference

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [桌面桥接](reference/studio-ipc.zh-CN.md) | 现行 | 2026-12-22 | 03046925a6f6 |
| [第三方依赖与分发](reference/third-party.zh-CN.md) | 现行 | 2026-12-27 | 52cea13bb423 |

## reference/api

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [订阅事件](reference/api/api-events.zh-CN.md) | 现行 | 2026-12-19 | a1594dad0df5 |
| [字段索引 · 546 个模型](reference/api/api-models.zh-CN.md) | 现行 | 2026-12-19 | b4e8c5201f92 |
| [CoreService HTTP 接口](reference/api/api-reference.zh-CN.md) | 现行 | 2026-12-22 | 5fa10f5dc98f |
| [HTTP 接口 · 243 个操作 · 196 条路径](reference/api/operations.zh-CN.md) | 现行 | 2026-12-19 | 94886f8225d1 |

## reference/api/openapi

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [维护 OpenAPI](reference/api/openapi/README.zh-CN.md) | 现行 | 2026-12-27 | d66ac46339ff |

## roadmap

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [发布核对与回退](roadmap/core-service-rust-migration.zh-CN.md) | 现行 | 2026-12-27 | 9e9b8fb10f00 |
| [路线决策](roadmap/decisions.zh-CN.md) | 现行 | 2026-12-27 | 6b6a0f226a0d |

## verification

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [如何选择验证范围](verification/README.zh-CN.md) | 现行 | 2026-12-29 | 0cbf0655902d |
| [实测对照 · 会议室预约系统](verification/results.zh-CN.md) | 现行 | 2026-12-28 | 32cd4715aaca |
| [CoreService 兼容性核对记录](verification/rust-port.zh-CN.md) | 现行 | 2026-12-28 | 542e49e07ace |
| [Windows 稳定性验证](verification/stability.zh-CN.md) | 现行 | 2026-12-28 | a30d6649a05a |
| [多仓库存复验 · Astra 两种模式与 Sol 派工](verification/stock-astra.zh-CN.md) | 现行 | 2026-12-29 | 5bea220e97f7 |
| [多仓库存复验 · Goal 验收与 Sol 派工](verification/stock-closure.zh-CN.md) | 现行 | 2026-12-29 | 9eb24ccb5314 |
| [多仓批次库存系统实测](verification/stock.zh-CN.md) | 现行 | 2026-12-29 | e583ab9d16d2 |

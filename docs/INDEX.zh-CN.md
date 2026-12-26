---
status: current
reviewed: 2026-12-26
---

# 文档索引

[English](INDEX.md)

[按任务阅读](README.zh-CN.md) · [验证记录](archive/INDEX.zh-CN.md)

运行 `npm run docs:index` 更新目录。末列为规范化换行后的 SHA-256 前缀。

## 入口

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [ZeekAgent 手册](README.zh-CN.md) | 现行 | 2026-12-22 | 755085a061a8 |
| [维护手册](STRUCTURE.zh-CN.md) | 现行 | 2026-12-19 | 77755a124a5b |

## architecture

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [CoreService 2.0 全面 Rust 化架构设计](architecture/core-service-rust.zh-CN.md) | 现行 | 2026-12-26 | 9cd1bac39992 |
| [执行与上下文](architecture/execution.zh-CN.md) | 现行 | 2026-12-22 | 5fc67c38d8d9 |
| [一条消息如何变成任务](architecture/system.zh-CN.md) | 现行 | 2026-12-22 | d2527e89694b |
| [工具权限与隔离](architecture/tools.zh-CN.md) | 现行 | 2026-12-22 | f1b58ceb68cb |
| [怎样判断验收是否通过](architecture/verification.zh-CN.md) | 现行 | 2026-12-22 | 331e57680587 |

## guides

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [复用一套工作步骤](guides/automation.zh-CN.md) | 现行 | 2026-12-19 | 337141458062 |
| [管理下一轮输入的内容](guides/context.zh-CN.md) | 现行 | 2026-12-19 | 359b1181ecfd |
| [单独运行 CoreService](guides/core-service.zh-CN.md) | 现行 | 2026-12-22 | 402565415fea |
| [查找数据和日志](guides/development-artifacts.zh-CN.md) | 现行 | 2026-12-19 | 0a1a3890c449 |
| [协调多个工作区](guides/hyperagent.zh-CN.md) | 现行 | 2026-12-26 | 6b386c57ed9c |
| [在 Linux 镜像中运行隔离的 MCP 服务](guides/mcp-container.zh-CN.md) | 现行 | 2026-12-26 | 566c6c1d79bc |
| [连接模型](guides/providers-and-models.zh-CN.md) | 现行 | 2026-12-22 | f1a9b18e846b |
| [数据保护与恢复](guides/recovery.zh-CN.md) | 现行 | 2026-12-22 | c4bf79d3b1b8 |
| [审查一次变更](guides/review.zh-CN.md) | 现行 | 2026-12-20 | dde47163def0 |
| [第一次工作区会话](guides/studio-client.zh-CN.md) | 现行 | 2026-12-26 | 669e595dd397 |
| [构建与调试 Studio](guides/studio-development.zh-CN.md) | 现行 | 2026-12-26 | a621087a968b |
| [任务卡住时怎么查](guides/troubleshooting.zh-CN.md) | 现行 | 2026-12-19 | c07108f44ee3 |

## implementation/core-service

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [安全地注册工具](implementation/core-service/tool-contracts.zh-CN.md) | 现行 | 2026-12-22 | 6628650d1216 |

## overview

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [仓库地图](overview/project-structure.zh-CN.md) | 现行 | 2026-12-22 | 0258cf995d42 |

## reference

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [桌面桥接](reference/studio-ipc.zh-CN.md) | 现行 | 2026-12-22 | 03046925a6f6 |
| [第三方依赖与分发](reference/third-party.zh-CN.md) | 现行 | 2026-12-22 | eb08cb24a5e6 |

## reference/api

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [订阅事件](reference/api/api-events.zh-CN.md) | 现行 | 2026-12-19 | a1594dad0df5 |
| [字段索引 · 546 个模型](reference/api/api-models.zh-CN.md) | 现行 | 2026-12-19 | b798ada8e1b7 |
| [CoreService HTTP 接口](reference/api/api-reference.zh-CN.md) | 现行 | 2026-12-22 | 5fa10f5dc98f |
| [HTTP 接口 · 243 个操作 · 196 条路径](reference/api/operations.zh-CN.md) | 现行 | 2026-12-19 | 94886f8225d1 |

## reference/api/openapi

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [维护 OpenAPI](reference/api/openapi/README.zh-CN.md) | 现行 | 2026-12-22 | 377d3b38d138 |

## roadmap

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [CoreService 2.0 Rust 迁移计划](roadmap/core-service-rust-migration.zh-CN.md) | 计划 | 2026-12-22 | 8fd93a4c64bb |
| [路线决策](roadmap/decisions.zh-CN.md) | 现行 | 2026-12-19 | dbe56b8b07cd |

## verification

| 文档 | 状态 | 复核日期 | SHA-256 |
|---|---|---|---|
| [如何选择验证范围](verification/README.zh-CN.md) | 现行 | 2026-12-22 | 83c504280e6a |
| [会议室预约系统实测](verification/results.zh-CN.md) | 现行 | 2026-12-20 | d4026976b382 |
| [CoreService 原生实现的验证记录](verification/rust-port.zh-CN.md) | 现行 | 2026-12-26 | b670f2c64713 |
| [Windows 稳定性验证](verification/stability.zh-CN.md) | 现行 | 2026-12-20 | 422e09a6803f |

---
status: current
reviewed: 2026-12-29
---

# 系统架构与阅读路线

[English](system.md) · [使用手册](../README.zh-CN.md) · [仓库地图](../overview/project-structure.zh-CN.md)

**Studio 负责交互，CoreService 负责执行，模型提出下一步。** 用一个例子串起各层。用户在工作区发送“修复重复导入并证明重启后仍有效”，界面先把它显示为待发送。只有服务接受并记录任务后，它才有明确的执行身份。模型建议的文件写入还要分别通过权限和版本检查。

## 先选一条阅读路线

| 想回答的问题 | 推荐顺序 |
| --- | --- |
| 哪种模式适合我的任务？ | [对照表与共用循环](execution.zh-CN.md) → [标准与 Goal](standard.zh-CN.md)或[极简](minimal.zh-CN.md) |
| 每轮到底发给模型什么？ | [提示词与工具](model-input.zh-CN.md) → [上下文与摘要](context.zh-CN.md) → [长期记忆](memory.zh-CN.md) |
| 从接单到验收，什么可以当作证据？ | [工具与授权](tools.zh-CN.md) → [验收判定](verification.zh-CN.md) → [执行证据](evidence.zh-CN.md) |
| 多个仓库如何协作？ | [协调与交接](coordination.zh-CN.md) → [工作区里的开发子任务](standard.zh-CN.md#委派的具体过程) |
| 断线或崩溃后如何继续？ | [进程与持久化](core-service-rust.zh-CN.md) → [事件续读](../reference/api/api-events.zh-CN.md) → [检查点](../guides/review.zh-CN.md) |

## 从输入到可见结果

~~~mermaid
flowchart TD
  R[Studio] <-->|受限 IPC| H[Electron 宿主]
  H <-->|本机 HTTP 与 SSE| A[CoreService]
  A <-->|队列与租约| T[Rust 运行宿主]
  T <--> P[策略与上下文]
  T <--> M[模型适配器]
  T --> G[授权与工具]
  G --> J[(操作记录)]
  T <--> J
  J --> V[按策略验收]
  V --> T
~~~

1. **受理**。宿主经受限桥接提交请求。服务绑定会话、工作区、模型和模式，记录回合和运行。排队中的工作仍在等待执行资格。
2. **执行**。持有租约的宿主构造请求。模型返回读取、修改或测试建议。服务重新校验权限，再执行操作并把结果交给下一轮。
3. **交付**。极简自主任务由 Agent 说明实际做过的检查。标准任务按要求核对。选择 Goal 后，验证重启行为还需要独立证据。真实缺陷可能令任务回到开发步骤。
4. **恢复界面**。宿主读取已提交的快照并订阅事件。重连后可恢复视图，接续执行则要另查租约、检查点和待确认的操作。

## 在日志和代码中区分这些对象

| 对象 | 表示什么 | 何时需要区分 |
| --- | --- | --- |
| 工作区 `workspace` 与工作副本 `working copy` | 注册项目边界与本次执行所用的文件视图 | 项目已登记，文件仍在准备 |
| 会话 `session` 与回合 `turn` | 一段历史与一次被受理的用户输入 | 同一会话可以继续旧任务或新开任务 |
| 开发任务 `development` 与运行 `run` | 延续的工作目标与具体一次执行 | 跟进沿用原任务设置，同时留下新执行记录 |
| 执行者 `invocation` 与调用尝试 `attempt` | 谁在工作与它的一次模型或工具尝试 | 一个 Agent 也会有多次请求 |
| 执行代次 `generation` 与上下文代次 `context_epoch` | 前者约束执行归属，后者决定上下文可见边界 | 清空上下文不会撤销文件操作 |
| 协调目标 `objective` 与工单 `work item` | 一次跨区委托与分派给具体工作区的一部分 | 工单完成后可能仍要核对联合要求 |

## 代码入口

| 关注点 | 入口 |
| --- | --- |
| 共享类型和校验 | [领域模型](../../core/domain/native/) · [HTTP 契约](../../contracts/api/) |
| 调度、执行与复核 | [调度器](../../core/scheduler/) · [运行时](../../core/runtime/) · [验收](../../core/verification/native/) |
| 持久化和查询 | [原生存储](../../adapters/storage/native/) · [历史数据](../../adapters/storage/history-rs/) |
| 页面和宿主 | [桌面桥接](../reference/studio-ipc.zh-CN.md) |

跨模块使用公开接口。调整依赖后，在根目录执行 `npm run ci:architecture`，检查 Rust 依赖关系、客户端导入、契约生成和开发入口。切换数据库前请阅读[原生构建验证记录](../verification/rust-port.zh-CN.md)。

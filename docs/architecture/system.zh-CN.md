---
status: current
reviewed: 2026-12-27
---

# 一条消息如何变成任务

[English](system.md) · [使用手册](../README.zh-CN.md)

~~~mermaid
flowchart TD
  R[React 界面] <-->|类型化请求和事件| P[沙箱预加载脚本]
  P <--> H[Electron 宿主]
  H <-->|本机 HTTP 与 SSE| S[CoreService]
  S --> M[选定的模型服务商]
  S --> W[工作区工具]
  S --> B[隔离浏览器]
  S <--> D[(SQLite、检查点与产物)]
~~~

### 跟随一条消息

1. 界面先显示待发送状态。受信任宿主校验操作，按需携带并发控制头，发送给选中的服务。
2. 服务持久保存回合，关联会话并将运行加入队列。调度器按可用名额领取任务。
3. [执行图](execution.zh-CN.md)选择上下文和工具。产生实际效果之前检查权限、归属和输入。浏览器与文件传输由宿主管理。
4. 提交后的变化产生[事件](../reference/api/api-events.zh-CN.md)。客户端重连后可重建界面。[验收](verification.zh-CN.md)把结论与当前输入绑定。

[CoreService 内部架构与故障处理](core-service-rust.zh-CN.md)

### 代码入口

| 关注点 | 入口 |
| --- | --- |
| 共享类型和校验 | [领域模型](../../core/domain/native/) · [HTTP 契约](../../contracts/api/) |
| 调度、执行与复核 | [调度器](../../core/scheduler/) · [运行时](../../core/runtime/) · [验收](../../core/verification/native/) |
| 持久化和查询 | [原生存储](../../adapters/storage/native/) · [历史数据](../../adapters/storage/history-rs/) |
| 页面和宿主 | [桌面桥接](../reference/studio-ipc.zh-CN.md) |

跨模块使用公开接口。调整依赖后，在根目录执行 `npm run ci:architecture`，检查 Rust 依赖关系、客户端导入、契约生成和开发入口。切换数据库前请阅读[原生构建验证记录](../verification/rust-port.zh-CN.md)。

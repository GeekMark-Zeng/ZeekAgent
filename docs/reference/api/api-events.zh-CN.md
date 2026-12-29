---
status: current
reviewed: 2026-12-29
---

# 订阅事件

[English](api-events.md) · [使用手册](../../README.zh-CN.md)

以 `text/event-stream` 打开 `GET /api/v1/events`，每个 `data` 是一个 JSON 事件。`session_id` 和 `run_id` 最多指定一个。两者都省略时订阅本机服务。

## 先选订阅范围

| 想更新的界面 | 查询参数 | 第一次连接 |
| --- | --- | --- |
| 全局状态 | 两个筛选都省略 | 先建立实时订阅，再核对当前状态 |
| 一个会话 | `session_id` | 同上，只处理该会话的变化 |
| 一次运行 | `run_id` | 可以从仍保留的事件开始，按快照和游标对齐 |

## 在快照与增量之间切换

~~~mermaid
sequenceDiagram
  participant C as 客户端
  participant S as CoreService
  C->>S: 建立事件流
  C->>S: 读取当前状态
  S-->>C: 快照与游标
  S-->>C: 已提交的事件
  C->>S: 使用 Last-Event-ID 重连
~~~

## 处理重连与重复消息

加载快照时先暂存事件。将已提交的快照作为基线，再按位置处理暂存的更新。

- `id` 是不透明游标，`sequence` 表示提交顺序。过滤后可以不连续。重连时使用最后成功处理的游标。非空 `Last-Event-ID` 优先于 `after`。
- 事件可能重复。本轮数据库代次内去重，同时核对运行代次和尝试标识。流式输出先临时展示，持久消息到达后再确认。
- 收到 410 时使用返回的快照地址和游标。运行快照见 `GET /api/v1/runs/{run_id}/snapshot`。过滤条件不匹配时重新建立正确范围的订阅。数据库代次变化后弃用旧游标。

查看[操作目录](operations.zh-CN.md#streamevents)。

**例子**　只订阅一个运行，连续看到序号 101、103、103。102 可能属于另一运行，不能由此判断丢包。对重复的 103 只处理一次，重连时带上最后成功应用的原始游标，不自行拼接序号。

[服务端事件流](../../../adapters/api/native/src/stream.rs) · [客户端事件位置](../../../packages/client-core/events/event-position.ts) · [运行快照](../../../packages/client-core/runs/run-snapshot.ts)

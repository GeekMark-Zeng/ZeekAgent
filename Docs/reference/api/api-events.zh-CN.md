---
status: current
reviewed: 2026-12-19
---

# 订阅事件

[English](api-events.md) · [使用手册](../../README.zh-CN.md)

以 `text/event-stream` 打开 `GET /api/v1/events`，每个 `data` 是一个 JSON 事件。`session_id` 和 `run_id` 最多指定一个。两者都省略时订阅本机服务。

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

- 首次运行级订阅可以回放保留事件。服务与会话订阅从当前时刻开始。加载快照时暂存事件。
- `id` 是不透明游标，`sequence` 表示提交顺序。过滤后可以不连续。重连时使用最后成功处理的游标。非空 `Last-Event-ID` 优先于 `after`。
- 事件可能重复。本轮数据库代次内去重，同时核对运行代次和尝试标识。流式输出先临时展示，持久消息到达后再确认。
- 收到 410 时使用返回的快照地址和游标。运行快照见 `GET /api/v1/runs/{run_id}/snapshot`。过滤条件不匹配时重新建立正确范围的订阅。数据库代次变化后弃用旧游标。

查看[操作目录](operations.zh-CN.md#streamevents)。

---
status: current
reviewed: 2026-12-15
---

# 并发、响应与恢复验证

默认运行、压力回放和持续运行验证不同问题。新版本需绑定源码修订、构建、依赖、系统和独立数据目录。先记录基线，固定执行名额、在途请求数、工具、断言与时限。切换负载前排空上一轮的执行、审批、浏览器和后台进程。

## 推荐运行档位

单机默认按 **5 个主任务、全服务 10 个同时在途的模型请求、每个任务 5 个子智能体执行槽**运行。这是三个独立维度，不是每个任务固定创建 5 个子智能体，也不是 30 个智能体同时请求模型。协作方式仍由主智能体选择；增加容量前须用实际工作集复测，不把一次通过的数量宣称为所有电脑、服务商和工具的绝对极限。

`CoreService/src/domain/models.py` 的 `Limits.concurrent_runs` 默认 5，由 `service/internal/runtime/assembly.py` 传给 `RunDispatcher.max_workers`；超出执行槽的 Run 持久排队。`concurrent_model_requests` 默认 10，由装配层建立共享 Semaphore，供主／子智能体和其他模型用途共用。两项在服务启动时生效；设置页分别显示任务并发和模型并发。`subagents_per_run` 默认 5，继续按运行冻结配置执行；嵌套等待沿用原有槽位释放规则，避免父任务占着槽位等待孩子。

物理模型窗口、执行名额与请求累计用量分开记录。工作区合同、文件归属、权限、隔离、审批和恢复在所有档位下使用同一组断言。

## 执行架构与事件延迟回归

依赖升级前后各跑三轮，独立重建测试目录，保持原来的名额、期限和工具组合。记录每轮业务耗时以及容量查询、事件循环和全量 GC 的分布，再比较各轮同一指标的中位数。不要同时运行全量测试。检查真实委托时，将模型调用、交付代码运行、正式验收分别记录，认证失败不能算作零耗时或零 Token 的成功任务。示例见[2026-12-13 升级对照记录](../archive/verification/shared/2026-12-13-dependency-upgrade.md)。

在 Windows 的 `CoreService` 目录执行[双目标满载测试](../../CoreService/tests/runtime/test_hyperagent_saturation.py)。测试需要已安装依赖的 StudioClient 和本地 Electron，运行时使用独立测试目录和离线模型。临时配置 24 个主任务名额，等 24 个运行和 10 个模型请求同时在途再放行。

```powershell
$previousSaturation = $env:ZEEK_HYPER_SATURATION
$env:ZEEK_HYPER_SATURATION = "1"
try {
    .venv/Scripts/python.exe -m pytest -qs tests/runtime/test_hyperagent_saturation.py
} finally {
    $env:ZEEK_HYPER_SATURATION = $previousSaturation
}
```

核对两个目标各自 14 个工作区的原文、正式验收、工单运行归属和汇报，要求每个目标只有一条最终通知。确认两组浏览器退出，全部执行名额可复用。记录容量查询、事件循环和回收停顿，分别报告 P95、极值和整个任务用时。该压力档不改变默认名额。

桌面回归应使用和源代码一致的独立构建，先按[双窗口负载](../../CoreService/tests/runtime/test_hyperagent_studio_workload.py)同时打开长会话、大型 Diff 与 20 张工单。保留 5 个运行名额、24 次真实点击和 90 秒结算时限。区分点击后面板展开与详情数据就绪，分窗口统计 HTTP 次数。服务器只在持久化成功后通知订阅者，重连要检查批次中间的每一个游标。

按[审批可点击延迟](../../CoreService/tests/runtime/test_hyperagent_approval_latency.py)交替测量安静窗口与普通事件积压。两组各 50 对，积压组每对加入 2,048 条普通事件。分别计时本地提交、查询开始、返回和双帧后真实命中按钮。检查两次状态变更入账且没有新增模型请求。界面响应不能由 IPC 次数推断。测量记录见[执行架构与桌面负载](../archive/verification/shared/2026-12-12-core-architecture.md)。

## 如何定位排队

| 观察点 | 需要的时间戳或状态 | 必须排除的误判 |
|---|---|---|
| 操作受理 | HTTP 收到、进入写队列、开启事务、提交、唤醒 | 按事务分别记录等待和持有时间。并行请求的累计等待不能当作墙钟耗时 |
| 工单领取 | 上游就绪、运行名额可用、工作副本就绪、领取、第一项工具或模型请求 | 等待审批、写入租约及结果未知的任务没有就绪。客户端收到事件的时间不能代表服务领取时间 |
| 执行响应 | 模型排队、请求在途、工具执行、回执落盘、事件发送与双帧命中 | ID、代次和游标须一致。重复事件、已取消请求和断线后的历史回放要分开统计 |
| 结案与回收 | 所有必需证据、每个目标的唯一结果、浏览器进程退出、名额归还 | 只看到最后一条回复不能证明已结案或后台进程已退出 |

[数据库连接池](../../CoreService/src/modules/storage/internal/persistence/connections.py)最多 16 个业务连接，禁止溢出，等待最多 15 秒。耗尽时按原请求身份核对结果。对共享写入队列记录只读查询、写事务、操作日志、检查点和事件各自的次数与尾延迟。合并写入不得跨越撤权、幂等键、提交边界或未确认的副作用。

## 桌面传输

生产链路仍为 React → 沙箱 preload → Electron 主进程 → HTTP/SSE → 独立 Python 服务。主进程的 HTTP 等待是异步的；JSON 解析、IPC 复制与事件处理仍消耗主线程时间。当前负载门槛通过时，无须为此增加一套网络工作进程。

| 通道 | 同时执行 | 最多排队 | 用途 |
|---|---:|---:|---|
| normal | 32 | 128 | 普通查询与业务请求 |
| control | 8 | 16 | 健康、停止／取消、审批、撤权、回答问题和继续运行 |
| stream | 16 | 0 | renderer 事件订阅；另保留一个私有浏览器宿主流连接 |
| transfer | 4 | 8 | 文件传输和 SDK 操作 |

数值集中在 `StudioClient/desktop/transport/capacity.ts`。优先级由宿主按登记的 operation ID 分配，renderer 不能自行提升。`ipc/activity.ts` 维护有限队列；队列满或等待超过 15 秒返回 `desktop_busy`。排队请求取消后不会执行；运行中的请求实际结束前仍占槽位。切换连接／页面代际时丢弃旧队列，拒绝迟到结果。

`transport/http.ts` 为各通道分别建立有界 keep-alive 连接池，SSE 和普通查询不会挤占停止、审批连接。复用连接不重新计算连接建立期限；切换连接和退出销毁旧池。保留 5 秒连接期限、普通请求 60 秒、首条消息创建 90 秒，以及 32 MiB 响应边界、版本和幂等身份。写操作不自动重发；取消 HTTP 不等于取消服务任务。

全局观察订阅通过 `/events?exclude_deltas=true` 在服务端加载 JSON 负载前跳过 `.delta`；完整运行流与存储事件不变。过滤选项绑定签名游标，不能用过滤游标续接完整流。改变选项须重新建立订阅再重读状态；旧完整流游标保持兼容。逐条 ACK、慢消费者恢复、断线续传、410 快照恢复及访问范围不变。

## HyperAgent 持续运行和故障回放

在 Windows 的 `CoreService` 目录将 `ZEEK_HYPER_REPLAY` 设为 `smoke` 或 `24h`，运行 `.venv/Scripts/python.exe -m pytest -qs tests/runtime/test_hyperagent_event_replay.py`。普通测试运行会跳过这项负载。验收使用单独的服务数据库、用户目录和十个临时项目。本地模型传输可返回真实 HTTP 429，后台 Electron 宿主实际打开页面、点击按钮，并等待延迟出现的结果。[持续运行用例](../../CoreService/tests/runtime/test_hyperagent_event_replay.py) · [工作区负载](../../CoreService/tests/runtime/hyperagent_replay_workload.py)

短测与全天回放分别记录。只有明确选择全天档时才运行 24 小时。需要原生堆采样时另外设置 `ZEEK_HYPER_NATIVE_HEAP=1`。在相同并发、相同输入和每批全部排空后比较 Python 保留对象、SQLite 内存与语句缓存、原生堆和进程私有内存。核对订阅数、句柄、浏览器子进程和临时文件是否回落。单看私有内存上升不能认定泄漏，短测稳定也不能取代长跑末段采样。

覆盖限流、断线、审批、停止、服务重启和迟到结果。要求已确认的原操作不重做，未知操作先核对，停服恢复后权限与文件归属仍生效。按相同时间点导出误差、失败、跳过与环境限制。

[历史测量与场景索引](../archive/verification/shared/concurrency-2026-12-15.md)保留分段读写、桌面输入、浏览器、内存和故障回放的原始条件。[双模式历史对照](../archive/verification/shared/harness-2026-12-15.md)记录当时测得的效果。[工作上下文与队列回归记录](../archive/verification/shared/architecture-2026-12-15.md)包含原六进程的失败、重复复验、24 并发和交接测试。跨构建结果仅用于定位异常，不替代当前验证。

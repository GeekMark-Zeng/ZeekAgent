---
status: current
reviewed: 2026-11-06
---

# 并发容量与负载验收

## 推荐运行档位

单机默认按 **5 个主任务、全服务 10 个同时在途的模型请求、每个任务 5 个子智能体执行槽**运行。这是三个独立维度，不是每个任务固定创建 5 个子智能体，也不是 30 个智能体同时请求模型。协作方式仍由主智能体选择；增加容量前须用实际工作集复测，不把一次通过的数量宣称为所有电脑、服务商和工具的绝对极限。

`CoreService/src/domain/models.py` 的 `Limits.concurrent_runs` 默认 5，由 `service/bootstrap.py` 传给 `RunDispatcher.max_workers`；超出执行槽的 Run 持久排队。`concurrent_model_requests` 默认 10，由装配层建立共享 Semaphore，供主／子智能体和其他模型用途共用。两项在服务启动时生效；设置页分别显示任务并发和模型并发。`subagents_per_run` 默认 5，继续按运行冻结配置执行；嵌套等待沿用原有槽位释放规则，避免父任务占着槽位等待孩子。

这些是同时占用资源的限制，不是 Token、任务总时长或质量限制。工作区合同、文件归属、隔离、权限准入、质量门禁、操作日志和检查点均不放宽。真实服务商的限流和模型速度可能使实际吞吐低于本机容量。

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

## 数据库并发

`storage/internal/persistence/connections.py` 使用 SQLAlchemy 异步连接池，最多 16 个业务连接、无额外溢出；等待连接最多 15 秒。耗尽返回带 `database_connections` 原因的 `capacity_exceeded`，调用方须保留原请求身份核对／重试，不得重复未知外部效果。

连接归还时 rollback；最终销毁仍使用 `TransactionClosingConnection`，防止异常回溯持有游标时拖住事务。业务写入和原生检查点仍共用原写入门禁。Saver、Store 保持独立连接；没有增加 Uvicorn worker、并发无序写入或更改数据库格式。实现依据为 SQLAlchemy 的[异步 SQLite 连接池](https://docs.sqlalchemy.org/en/20/dialects/sqlite.html#pooling-behavior)及[归还时回滚](https://docs.sqlalchemy.org/en/20/core/pooling.html#reset-on-return)语义。

## 可重复验证

性能对照单独运行，不与构建或其他压测争抢 CPU。默认回归不运行负载样本；负载测试显式启用，使用独立临时目录，不访问真实 Provider、开发数据或工作区文件。

在 `StudioClient/` 先构建 preload，然后运行：

~~~powershell
npm run build
$env:STUDIO_LOAD_TEST = '1'
$env:STUDIO_LOAD_LABEL = 'current'
$env:STUDIO_LOAD_ENFORCE = '1'
npx vitest run tests/desktop-concurrency-live.test.ts
$env:STUDIO_LOAD_STRESS = '1'
$env:STUDIO_LOAD_LABEL = 'stress'
npx vitest run tests/desktop-concurrency-live.test.ts
~~~

标准负载：8 批 × 64 请求、6 条事件流，每批含 4 个 2 MiB 快照。加压：30 批 × 128 请求、11 条事件流、8 MiB 快照。每 50 毫秒发起窗口操作和业务控制请求。真实 Electron、生产 DesktopHost/preload/HTTP/SSE 处理通信；独立测试服务提供可控响应，不冒充真实 CoreService 或模型。

门槛：请求无错误，完整流连续且无重复／乱序，renderer 无 Node；控制请求 P95 <250 ms，窗口 IPC P95 <100 ms，事件延迟 P95 <250 ms，主进程事件循环 P95 <50 ms、最大 <250 ms。报告同时保留普通读取延迟、连接次数、字节数及内存峰值，不能只报告最优指标。该门槛针对列明负载，不覆盖 32 MiB 极限消息的持续洪峰。

在 `CoreService/` 运行：

~~~powershell
$env:ZEEK_LOAD_TEST = '1'
$env:ZEEK_LOAD_LABEL = 'current'
python -m pytest tests/runtime/test_concurrency_load.py -q -p no:cacheprovider --basetemp=../.dev/studio-client/tmp/concurrency-current
python -m pytest tests/api/test_run_capacity.py -q -p no:cacheprovider --basetemp=../.dev/studio-client/tmp/capacity-current
~~~

服务端负载使用真实 RunDispatcher、LangGraph、动态任务合同、SQLite 日志和检查点，模型传输为可控替身：5 个主任务分别分派 5 个子任务，执行限定文件读取、结构化交付、父任务接收；核对 25 个结果和 5 个确认检查点，180 秒内完成且无失败。该编排夹具关闭自动质量复核，不能据此声称真实 Coding 成品质量或真实服务商吞吐已验收；质量与权限边界另由既有回归守护。

`tests/api/test_run_capacity.py` 验证任务与模型容量分离，以及 10 个模型请求占满时健康和取消仍可用。`tests/persistence/test_connection_reuse.py` 验证复用、排队取消、未提交回滚及耗尽反馈；事件过滤、游标、事务取消、写锁、检查点和文件归属需要一起回归。

本批原始报告在 `.dev/studio-client/reports/concurrency-2026-11-06/`，日期限定的观察与局限见[验收记录](../archive/verification/studio-client/concurrency-2026-11-06.md)。

---
status: current
reviewed: 2026-11-21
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

### 工作副本就绪后的任务领取

两个调度器先用只读连接探测队列。Run 与续办共用一次查询，后台作业先筛选可领取的种类、期限、排除项及标题优先级。队列为空时直接返回，其他事务可以继续持有写锁。有候选时，领取事务重新检查资格，再更新所有权。待领取作业和续办使用局部索引，已结束记录不占用这些索引。

2026-11-20 的回归在另一事务持有写锁期间检查两个空队列。旧实现两次都等到测试的 2 秒期限，新实现两次都在持锁期间返回。沿用下方六进程命令和原 8 秒审批期限，在两组全新数据目录中通过 12/12。按数据库事件时间，工作副本作业成功到 Run 进入运行用了 45.6–63.4 毫秒，Run 创建到审批请求落库用了 5.613–7.563 秒。另一次与客户端构建同时进行的定向回归超过 8 秒，当时副本成功到运行约 88 毫秒，约在第 8.069 秒才确认检查点。该次回归未采集 CPU 调用栈，无法将执行阶段的延迟归因到具体函数。

新任务可能在工作副本准备好之前进入队列。副本或分叉作业成功时，数据库在同一事务中更新副本状态并确认快照；只有提交成功，才通知本服务的运行调度器立即重新扫描。多个通知可以合并。通知本身不授予执行资格：领取仍检查副本是否就绪、任务状态、工作区占用和执行槽位。回滚不发送就绪通知；服务重启时仍扫描持久队列，原有的一秒轮询保留作兜底。

副本准备本身也是后台作业。新作业入队或重新排队的事务提交后，数据库通知后台作业调度器；内部服务提交的作业和 HTTP 接口提交的作业一样，无须等下一次轮询。变更采集或 Git 作业释放工作区占用的事务提交后，数据库会通知等待的运行任务。仅请求取消但仍持有占用时不会释放，也不会发出释放通知。两个调度器分别检查自己的队列、执行名额和占用条件。

工作区占用检查在一次 SQLite 查询中核对活动会话、文件采集、Git 作业、未完成或结果未知的操作，以及尚未安全退出的进程。检查只排除调用方自身允许忽略的作业或副本，不缓存忙闲结果。包含 5,000 条历史操作和 5,000 条历史进程的对照及适用范围，见[工作区采集与任务领取复验](../archive/verification/core-service/workspace-review-2026-11-19.md)。

在 `CoreService/` 下执行以下命令，六个独立进程会同时验证“调度器刚刚查空，副本随后提交”这一时序。回归沿用原审批场景的 8 秒期限，同时要求调度器收到通知，避免偶然靠轮询通过。复现条件、长尾与测量口径见[工作副本就绪到任务领取的六进程复验](../archive/verification/core-service/working-copy-dispatch-2026-11-18.md)。

```powershell
.\.venv\Scripts\python.exe -m pytest -q -n 6 --dist each tests/api/test_copy_dispatch.py::test_ready_copy_wakes_a_parked_worker_before_its_next_periodic_scan
```

### 维护期间的任务领取与首次审批

2026-11-21 的定序回归让调度器在维护独占期间处理一个已排队的普通 Run。旧实现先领取任务再等待维护，界面显示运行中，取消超过 5 秒仍未结算。现在调度器在领取前尝试取得共享维护许可，并把同一许可持有到执行结束。受阻任务留在持久队列，可以直接取消。维护释放后主动通知调度器。已有执行仍按原停机和恢复路径结算。

同时复验原 8 秒工作副本用例。首轮受限环境中六次审批后的原生写入进入结果待核对。在允许测试目录执行原生写入的同机六进程复验中，4/6 通过，另外两次超时发生在首次审批前。副本成功到 Run 进入运行态为 53.4–68.1 毫秒。服务阶段计时和临时函数采样显示，后面还有冷模型适配器初始化、必需的任务约束分析、快照准备及本机浏览器能力探测。部分进程还在测试要求的「查空后才允许提交副本」定序中多等了一次调度轮询。

仅将必需约束分析与准备并行时，六进程仍有 3 次超时。把已登记浏览器工具的服务自有页面探测也放入准备阶段后，用两个全新的数据目录组重复原命令，两轮均 6/6 通过。12 次副本成功到进入运行态为 52.1–67.5 毫秒，Run 创建到首次审批落库为 5.938–7.189 秒。各轮都继续执行审批、原生文件写入、排队任务和配置代次断言。测量使用本机临时库与受控模型传输。项目工具仍在实际调用时核验当前权限、归属及快照。[调度回归](../../CoreService/tests/runtime/test_dispatcher_shutdown.py) · [首轮准备](../../CoreService/tests/runtime/test_startup_preparation.py)

## 可重复验证

后台作业已经领取、仍在等待维护锁时，用户取消也能直接结算。调度器在取消事务提交后收到通知，一次查询所有活动作业里需要取消的 ID。进入处理器之前再核对租约和状态。任务等待维护锁期间取消时只结算任务记录，项目处理器不会启动；已经进入处理器的任务继续走原来的清理和恢复流程。

2026-11-21 使用真实调度器和临时 SQLite 复现了任务停在「正在取消」并超过原 5 秒测试期限。修复后，维护锁尚未释放时该任务即已取消，后续作业可正常领取。将此场景、领取之后执行之前的取消、工作副本就绪唤醒这三个用例以 `-n 6 --dist each` 同时运行，18/18 通过，工作副本用例沿用原 8 秒期限。在六个独立数据库中，按同一任务的持久事件时间计算，`cancelling` 到 `cancelled` 为 13.00–23.25 毫秒，副本作业成功到 Run 进入运行态为 52.38–57.41 毫秒。这两段时间各自只覆盖对应的服务端状态转换。

### 队列非空但暂时无法领取

为一个已排队的 Run 建立两种等待条件，分别是工作副本尚未就绪，以及变更作业占有工作区。让另一事务持有业务库写锁后，旧的领取逻辑在两种情况下都用尽了 2 秒观察期限。只读预检当时仅检查有无排队记录，随后进入写事务才检查领取条件。

现在预检与领取共用会话、前序任务、工作副本和工作区占用条件。暂时无法运行的队列可在持锁期间返回。可运行时，写事务再次检查条件，只读取排序最靠前的一条 Run；续办查询同时读取唤醒类型。历史写入也移除了每条消息和每个 Turn 各一次立即被覆盖的会话查询，原有归属与可见性校验仍在同一事务执行。

在两组全新临时库中，以 `-n 6 --dist each` 运行上述两个持锁场景及原 8 秒工作副本唤醒测试，每组 18/18 通过。12 个唤醒样本从工作副本作业成功到 Run 进入运行态为 43.21–77.72 毫秒，从 Run 创建到首次审批事件为 6.999–7.464 秒。计时取自同一 SQLite 库的持久事件。另有 14 项续办、输入与首轮受理回归通过。[领取与唤醒回归](../../CoreService/tests/api/test_copy_dispatch.py)

### 模型初始化期间的服务响应

另一个混合负载发现了后台标题作业对交互作业的影响。两个普通会话已进入运行态，让两次标题请求保持等待，再提交协调目标。两个后台 worker 都在等标题，协调作业从排队到开始用了 8.139 秒，直到测试释放标题请求才被领取。单独运行的作业调度回归也复现了这一等待。

有两名以上后台 worker 且存在其他作业类型时，标题生成最多占用总数减一，余下名额可处理交互请求及工作副本准备。前台 Run 和模型请求仍服从各自的并发配置。修复后，在同样的两个慢会话场景中，协调作业排队 86.66 毫秒即被领取；服务上限设为 3 时，两个普通 Run 和一个受管 Run 同时占位，其余工单继续排队。数值来自这两次本机受控模型实验的数据库事件。[后台作业回归](../../CoreService/tests/persistence/test_jobs.py) · [共享执行名额回归](../../CoreService/tests/api/test_hyperagent_dispatch.py)

同日六进程服务端全量回归有两项超过测试的 5 秒观察期。Anthropic 探测及普通任务从排队到领取分别约为 33 和 37 毫秒。普通任务已记录主模型打开耗时 16 毫秒，工作流注册在本轮启动后 62 毫秒完成。其后到下一个运行状态事件相隔约 7.87 秒。原运行缺少这段时间的调用栈，无法进一步精确归因。

在六个新进程中对这两项单独采样，Anthropic SDK 冷导入为 3.17–3.22 秒。即使使用 Anthropic，已安装的 LangChain 原生结构化策略在首次绑定时也会读取 OpenAI 兼容类型。采样还观察到普通任务在服务事件循环中构建执行图。用并行 HTTP 状态查询分别验证，两处冷初始化都曾挡住查询。现在图构建及结构化策略的兼容加载使用原有的受控工作线程，图准入、模型调用和结果校验继续走原路径。启动记录新增执行图准备和外层图编译两项耗时。[服务响应回归](../../CoreService/tests/api/test_model_preparation_responsiveness.py)

本轮全量结果为 5,379 项通过、1,176 项跳过、2 项超时。修复后，两个原失败用例、两个状态查询回归及原 8 秒工作副本用例以六进程分别运行，30/30 通过。相同 Anthropic 用例、相同本地响应及相同六进程负载下，按作业开始到成功的数据库时间计算，修复前一组为 4.603–4.618 秒，修复后一组为 4.328–4.392 秒。两组均完成四次实际适配器请求，包括工具调用、工具结果续办和结构化输出校验。该范围只描述这两组本机样本。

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

传输层原始报告在 `.dev/studio-client/reports/concurrency-2026-11-06/`，日期限定的观察与局限见[传输层验收](../archive/verification/studio-client/concurrency-2026-11-06.md)；完整 UI、浏览器与恢复的混合负载见[2026-11-07 实测记录](../archive/verification/studio-client/mixed-load-2026-11-07.md)。

## 完整应用混合负载

`StudioClient/tests/helpers/run-mixed-load.mjs` 启动实际生产构建、沙箱 preload、React 页面、随包 CoreService、真实 SQLite／LangGraph 和 Chromium 验证宿主。独立本机模型夹具只负责稳定地产生协议输出，不访问真实 Provider，不据此评价模型能力、真实 Token 成本或 Coding 产物质量。历史消息与大 Diff 是专门生成的 UI 数据，不伪装成真实开发成果。

工作集为 480 条含 Markdown／代码块的历史消息、一个约 8 万行的固定版本 Diff，以及 5 个并发只读任务，每任务执行 12 次真实浏览器场景。场景检查点击、可信键盘输入、连续动画、localStorage、独立上下文、禁用 Node 和外网拒绝，保存真实截图与服务回执。自动验收策略仍保持默认；本夹具按现有只读观察规则不另起重复验证。固定的测试模型 usage 字段只用于协议兼容，不作为成本数据。

在 `StudioClient/` 完成 `npm run prepare:sidecar` 与 `npm run build` 后运行：

```powershell
$env:STUDIO_MIXED_LABEL = 'current'
$env:STUDIO_MIXED_CYCLES = '12'
$env:STUDIO_MIXED_ENFORCE = '1'
$env:STUDIO_MIXED_RECOVERY = '1'
node tests/helpers/run-mixed-load.mjs
```

脚本输出专属临时根目录；先用 Computer Use 打开 `Mixed load - long history`，再向该根目录的 `command.json` 写入 `{"action":"start"}`。运行中打开“最近任务”的大 Diff，滚动历史和 Diff、使用消息定位、切换到任务浏览器页面；通过 `{"action":"phase","name":"diff-scroll"}` 划分测量阶段。全部任务完成后写入 `{"action":"finish"}`，由正常应用退出流程停止自己的服务。15 分钟期限只保护测试进程，不是产品任务时限。所有资料位于 `.dev/studio-client/tmp/mixed-load/`；不清空默认开发 profile，也不写入 ZeekTest。

恢复夹具在第一个任务完成两次浏览器操作、下一次模型响应尚未返回时取消，确认取消状态和检查点后按原版本／generation 继续。最终断言五个任务与检查点成功、每任务恰好 12 个成功浏览器进程、原文件摘要不变、已完成操作身份与结果保留；重放或额外执行会使检查失败。在工具外部效果未明确时取消是另一种场景，必须保留未知结果并拒绝无条件重放，不能用上述安全取消的结论覆盖它。

采样包括主进程事件循环、CPU profile、HTTP 路径／次数／耗时、真实 preload 窗口 IPC 和健康请求、renderer 帧间隔／长任务／真实输入到后续绘制、JS heap 与各 Chromium 进程工作集。Electron 工作集之和不是整台机器物理占用，也不包含独立 Python 服务。CPU profiler、Computer Use 和采样本身有成本；报告要同时列冷加载、稳定运行、峰值和测试环境，不以 P95 隐藏尖峰。稳定混合负载沿用主循环 P95 <50 ms、窗口 IPC P95 <100 ms、控制请求 P95 <250 ms 的目标，并独立审视 >250 ms 的主进程停顿和冷渲染长任务。

当前首先削减无效请求与离屏布局，HTTP/SSE 保留在受信主进程。只有实测解析、序列化或传输队列成为持续热点时，才考虑 `utilityProcess`：保留主进程准入、受限请求协议、取消身份、SSE ACK／游标与断连恢复，把运输与解析移出，不把任意网络或 Node 能力交给 renderer。参照 Electron 的[主进程性能建议](https://www.electronjs.org/docs/latest/tutorial/performance)及[utilityProcess](https://www.electronjs.org/docs/latest/api/utility-process)；是否迁移由本应用数据决定。

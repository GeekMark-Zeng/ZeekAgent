---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# 原生崩溃与运行日志（S77）

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


## 2026-10-10 的证据

用户提供的终端输出来自 `zeekagent-studio.exe` 的 Rust 主线程：`alloc/src/rc.rs:3771` 的 `inc_strong` 检查失败，本机 Rust 1.97.1 源码对应 `strong != 0`，随后以不可展开的 panic 中止。`0xc0000409 / STATUS_STACK_BUFFER_OVERRUN` 是进程退出状态，不能单凭这个名称认定发生了栈缓冲区溢出。

Windows Application 日志另有 21:15:43 的客户端异常，代码 `0xc0000374`，故障检测模块为 `ntdll.dll`。WER 归档只保留了 `Report.wer`，事件引用的临时 `.dmp` 已不存在。这表明需要继续排查客户端原生层的内存／生命周期问题，不能用“服务连接失败”概括，也不能把检测模块当成根因。

现有 `core-dev.log` 中最近的服务实例包含正常启动、关闭记录，没有这次 Rust panic 的调用栈。当前证据不足以确定是 Tauri/WebView2 依赖还是具体调用路径造成的问题；本批不通过关闭安全检查、切换优化模式或盲目改动依赖来掩盖崩溃。

## 新增日志

Windows 默认位置：`%LOCALAPPDATA%\dev.zeekagent.studio\logs`。设置 `STUDIO_PROFILE_DIR` 时使用该 profile 的 `logs` 子目录。连接面板显示「客户端诊断日志」的完整路径。

| 文件 | 内容 |
|---|---|
| `studio-dev.log` / `studio.log` | 开发版／安装版客户端结构化诊断 |
| `studio-dev.1.log`、`.2.log` / 对应安装版文件 | 4 MiB 轮转后的两份历史日志 |
| `studio-dev.panic.log` / `studio.panic.log` | panic 时常规日志锁被占用的备用文件 |
| `studio-dev.process.log` / `studio.process.log` | S78 独立进程记录的原生退出码，1 MiB 轮转并保留两份历史 |
| `core-dev.log` / `core.log` | 内置服务标准错误；已开启 Python faulthandler |

客户端记录 PID、线程、毫秒时间、启动／退出请求、服务启动及退出观测、HTTP 操作名称与失败代码、订阅中断和运行／阶段状态。Rust panic 使用 `Backtrace::force_capture()`，即使未设置 `RUST_BACKTRACE` 也会采集并同步落盘，同时输出至开发终端。

前端未捕获异常、Promise 拒绝和 React 错误边界记录异常类别与栈帧位置，不复制错误消息中的对话内容；前端上报限速为每分钟 20 次。日志不主动记录请求／响应正文，常见凭据字段、Bearer 和 URL 用户凭据会脱敏。日志保存在本机，不自动上传。

操作系统直接终止进程、堆损坏的原生异常或进程被强制结束不保证执行 Rust panic hook。遇到这类问题，仍需结合 Windows 事件与可用转储分析。最早期日志初始化之前的 panic 会输出至终端。

S78 在 Windows 启动一个无窗口的独立监测进程，只申请父进程的查询与等待权限，持有进程句柄以避免 PID 重用。父进程结束后记录 `native_process_exit`、父 PID 和十六进制退出码；不附加调试器、不读取进程内存、不自动重启或恢复任务。监测器自身也被终止、系统关机／断电，或启动早于监测器成功附加时，仍可能没有退出记录。此日志提供终止证据，不等同于调用栈或转储。

Windows接口依据：[OpenProcess](https://learn.microsoft.com/windows/win32/api/processthreadsapi/nf-processthreadsapi-openprocess)、[WaitForSingleObject](https://learn.microsoft.com/windows/win32/api/synchapi/nf-synchapi-waitforsingleobject)和[GetExitCodeProcess](https://learn.microsoft.com/windows/win32/api/processthreadsapi/nf-processthreadsapi-getexitcodeprocess)。等待只发生在无窗口辅助进程，先等待进程句柄就绪，再读取退出码。

## S78：再次异常中断与耗时调查

2026-10-10 22:46:18 启动的开发客户端 PID 7264，在 23:26:01 后日志突然停止，未记录正常退出请求、Rust panic 或前端错误；23:30:18 出现下一个启动实例。用户未保留终端退出码，Windows 事件中未找到对应的新崩溃记录。此前 21:15 的 `0xc0000374` 不能直接作为这一次的退出码。服务日志没有新的 Python 崩溃堆栈。因此，本次仍不能确认原生内存／生命周期错误的具体调用链。

只读分析小游戏最后一轮 `run_192e1881247248108a1a3a55ad0d2432`：

| 环节 | 已记录数据 |
|---|---|
| 总活动时长 | 39 分 27 秒，随后暂停 |
| 主 Agent 模型调用 | 31 次，合计约 7 分 36 秒 |
| 第一轮 code-reviewer | 26 分 16 秒，36 次模型调用；20 次文件读取和 17 次产物读取 |
| 第二轮 code-reviewer | 约 4 分 15 秒，中断后取消；15 次模型调用 |
| 原生验证阶段 | 尚未进入，仍处于 execute |

时长按已保存的 Run、Invocation 和 Attempt 元数据计算；包含委派等待的工具耗时不可与子任务耗时重复累加。审查耗时是真实记录，不能全部归因于本机性能或模型供应商。

发现两处可直接改进的执行开销：主 Agent 在原生验证阶段之前自行反复委派全面审查；全局 SSE 每次运行心跳都刷新所有已订阅查询，重复生成不可变列表快照。当时列表快照条目占约 1.4 GB，数据库约 3.6 GB。此数据表明查询放大，但不能证明它导致了原生堆损坏。

修正包括：按事件类型及运行／会话范围刷新，合并短时间内的重复事件，忽略状态不变的心跳；已完成运行快照加载的对话取消冗余消息列表订阅；全局订阅在 Rust 层丢弃无消费者的 token 增量并保留正确游标，当前对话仍接收完整增量。不会主动清理真实数据库，已有数据库文件不会因此立刻缩小。

内置操作指导升级为 `zeek.coding/2`，强调按任务范围检查、缩小读取范围、复用已有证据和修复后定向复核。在启用原生验证时，主执行阶段明确收到后续验证由服务调度的说明，避免重复的一般测试／审查委派。保留用户明确要求的专家、所有权限与检查点边界；已接受运行冻结的 Agent 指导不被改写，新指导在新轮次生效。此处验证了调度说明和协议行为，尚未重新运行完整小游戏来量化端到端加速。

## 再次发生时

记录发生时间，并保留对应客户端日志、轮转文件、备用 panic 文件以及服务日志。先区分 `rust_panic`、`frontend_error`、`stream_interrupted` 和普通业务运行失败；不要把连接中断直接认定为服务崩溃，也不要在未知副作用状态下自动重发任务。

S77 使用独立测试子进程验证：移除 `RUST_BACKTRACE` 后主动 panic，父进程仍能从文件读到 panic 和完整测试调用栈。轮转／脱敏、网络故障、连接配置和前端异常记录已进行定向测试。实机只读检查期间未复现用户的原生崩溃；这不等于根因已修复。

## 会话呈现与兼容

对话移除逐动作时间和 Streaming 标签。当前任务只保留一处状态／运行耗时；等待、暂停或连接不确定时不继续推算，结束后读回服务端 `elapsed_ms` 并将耗时留在对应轮次。子 Agent 入口展示名称，状态仍通过图标与提示表达。

新服务在计划完成时将 `details.completed_at` 写入原有 PhaseSummary 开放元数据，并在重放时保留原时刻，不需要数据库迁移或新增接口。客户端据此把计划卡片留在计划结束处；旧记录优先根据 `.plan/` 写入、结果和紧接的总结定位，无法辨识时退回原轮次末尾。历史计划不会作为最新任务的执行按钮。语言按钮与主题、设置一起位于截图所示的左下工具栏。

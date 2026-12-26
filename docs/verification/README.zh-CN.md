---
status: current
reviewed: 2026-12-26
---

# 如何选择验证范围

[English](README.md) · [使用手册](../README.zh-CN.md)

优先执行能覆盖本次变更的最小测试集。修复缺陷时先复现失败。测试数据和日常库分开。

| 改动 | 根目录命令 |
| --- | --- |
| 入口路由 | `npm run test:entry` |
| 桌面组件 | `npm test -- tests/client/hyperagent-message-panel.test.tsx` |
| 服务行为 | `npm run core:test -- -p zeekagent-coordination` |
| HTTP 契约 | `npm run check:contracts` 和 `npm run test:contracts` |
| 文档 | `npm run test:docs` 和 `npm run check:docs` |
| 桌面发行 | `npm run desktop:pack` 核对发布内容。再运行 `npm run test:sidecar` 检查监督进程、原生 CLI 和隔离工作区的重启回读。 |

### 验证真实桌面

使用临时配置。打开工作区，查看历史任务和差异，切换语言与主题，在窄窗口核对键盘焦点。覆盖拒绝权限、断线、待处理任务和正常退出。准备好桌面运行时后，使用 `npm run test:desktop-live` 运行 Windows 专项测试。 测试包括关闭窗口后 500 毫秒内隐藏、退出过程中再次启动不显示窗口，以及内置服务停机和存储刷新。

### 对比负载

使用装有 Rust MSVC 工具链、Node、Electron 和锁定版 Python 测试环境的 Windows x64 主机。在仓库根目录执行 `npm run fixtures:setup` 和 `npm run prepare:sidecar`。用 `node evals/runners/runtime.mjs` 单独核对当前源码、编译器、Node 版本和包内文件，无需启动负载。整组对照期间保持工作树和运行时包不变，源码或清单摘要发生变化的样本无效。

| 命令 | 服务和驱动 |
| --- | --- |
| `npm run eval:load` | 原生服务独立运行，Python 驱动和本地模型通过回环 HTTP 与服务通信。 |
| `npm run eval:load -- --legacy` | 由锁定的测试环境加载旧服务，Python 驱动、进程内 ASGI 请求和模拟模型传输都在服务进程内，无需旧桌面启动器。 |

两侧共用包内浏览器工作进程、SDK 和[测试负载](../../tests/benchmarks/test_hyperagent_saturation.py)。每轮 2 组各 14 张工单，24 个执行名额、10 个模型名额、142 次本地请求。业务时限 120 秒，子进程时限 200 秒。至少运行三对，交替安排先后顺序，保留失败轮次，先按轮计算 P95 再取中位数。

清理标记不足以证明进程正常退出。两侧都只等待同一个浏览器进程，要求 12 秒内以零退出码结束。旧版子进程带 `-X faulthandler`。若发生异常，在本机保留退出码和可用的故障栈，诊断复测与完整配对数据分开报告。参见 [Windows 对照结果](rust-port.zh-CN.md#paired-gate)。

单独列出服务峰值和 `service_and_browser_peak_mib`。后者每 50 毫秒同时采集服务与浏览器进程树，结合 `max_gap_ms` 判断采样延迟。两侧的 `event_loop` 都来自 Python 驱动，只有旧服务与它共享事件循环。比较进程内存和 CPU 时要注明统计范围差异。

| 指标 | 统一口径 |
| --- | --- |
| 总工作集峰值 | `service_and_browser_peak_mib.with_driver` 逐次合计服务、驱动和浏览器。旧版共用进程只计一次。工作集之和可能重复统计共享内存页。 |
| 负载结束后的占用 | `live_mib.with_driver` 在保持配对的情况下，等待 300 毫秒再采集三方合计，实际间隔见 `delay_ms`。原有 `released_mib` 在两版的停机流程中采集时点不同。 |
| 写入等待 | 同时给出采样次数。Python 记录获取锁的等待时间，Rust 记录已提交的作业等待写线程的时间。 |

执行 `npm run eval:room -- sundial-0123a` 只输出固定任务文本，不发送消息。每次换用新目录，并在桌面端单独确认模型和模式。

- 保持模型、提示词、权限、验收要求、并发数和超时不变。使用独立工作区，单独记录人工干预。
- [事件回放](../../tests/runtime/test_hyperagent_event_replay.py)提供两种短测。将 `ZEEK_HYPER_REPLAY` 设为 `smoke` 时跑 2 轮，设为 `burst` 时连续跑 40 轮。后者在第 20 轮重启，每次停机后检查数据库完整性和浏览器进程回收。只有 `24h` 可以评定长期资源趋势。设置 `ZEEK_HYPER_NATIVE_HEAP=1` 可对比原生堆的已分配量与已提交量。SQLite 单独统计整个进程的占用，静态链接时可能没有该项。
- 服务商测试会传出数据并可能计费。实际用量、缓存读取和服务商错误与离线结果分开记录。不要保存密钥或未限制范围的请求正文。

### 复现 400 张工单的回放

在仓库根目录新开 PowerShell。每轮派发 10 张工单，模型由本地脚本模拟，实际使用配对的 Electron 浏览器。临时目录中的日志记录了重启、资源采样和最终状态。pytest 会清空指定的测试目录，须每次新建。

原生服务在第 20 轮后重启。重复提交重启前最后一个请求，应返回原来已完成的目标，不能增加模型调用。每轮预期 41 次本地请求，40 轮另计 13 次注入限流，共 1,653 次。两次停机后都要通过 SQLite 完整性和外键检查，浏览器进程无残留。 确认服务在明确关停前始终存活，内存数据缺失则不接受样本。按两次进程分别报告原生堆、SQLite 和进程内存趋势。

```powershell
$env:ZEEK_NATIVE_ENDURANCE = '1'
$env:ZEEK_TEST_PACKAGED = '1'
$run = Join-Path $env:TEMP ('zeek-replay-' + [guid]::NewGuid())
npm.cmd run fixtures:test -- -q -s --basetemp=$run tests/benchmarks/test_native_endurance.py -k service_restart
```

### 验证两个 Studio 窗口

新开 PowerShell，确保离线缓存中有锁定的 Cargo 依赖。先执行 `npm run desktop:pack`，保留默认构建和发行目录。测试前后都会核对已装运行时、发行包和源码。一个窗口打开 481 条消息和 8 万行差异，另一个窗口在 5 个工作区处理 20 张只读工单，测量 24 次真实点击。 原生测试使用离屏窗口并关闭后台节流。测试期间暂缓 5 个模型回复，测量 20 次初访和 4 次重访。报告 P95 时注明刷新率及两帧计时方式，前台窗口单独验证。

```powershell
$env:ZEEK_HYPER_STUDIO_LOAD = '1'
npm.cmd run fixtures:test -- -q -s tests/benchmarks/native_studio_workload.py
```

[Windows 稳定性](stability.zh-CN.md) · [会议室实测](results.zh-CN.md) · [测试数据](../../tests/evaluation/tide/fixtures/)

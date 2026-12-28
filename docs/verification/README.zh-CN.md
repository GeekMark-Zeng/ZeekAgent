---
status: current
reviewed: 2026-12-29
---

# 如何选择验证范围

[English](README.md) · [使用手册](../README.zh-CN.md)

先运行能覆盖改动的最小测试集。修复缺陷时先复现失败，再修改实现。自动化测试使用独立资料目录和测试项目，避免影响日常数据。

| 检查对象 | 在仓库根目录运行 |
| --- | --- |
| 启动入口与架构 | `npm run test:entry` 和 `npm run check:architecture` |
| 客户端界面 | `npm test -- tests/client/hyperagent-message-panel.test.tsx` |
| 服务端策略 | `npm run core:test -- -p zeekagent-coordination` |
| 公共接口 | `npm run check:contracts` 和 `npm run test:contracts` |
| 文档 | `npm run test:docs` 和 `npm run check:docs` |
| Windows 运行时 | `npm run prepare:sidecar` 后执行 `npm run test:sidecar` |
| 桌面发行包 | `npm run desktop:pack` 核对构建产物与原生程序 |

## 验证真实桌面

使用临时资料目录和专用工作区。检查历史任务及其变更，切换语言与主题，在窄窗口验证键盘导航。拒绝一次审批，断线重连，退出前核对待处理任务。仅在可丢弃的测试项目中验证恢复。选择一个检查点，检查恢复预览列出的影响，恢复后核对文件、原始消息及任务权限是否与所选位置一致。

准备好内置服务后，通过 `npm run test:desktop-live` 运行 Windows 集成测试。测试覆盖关闭窗口后 500 毫秒内隐藏、退出期间再次启动不能重开窗口，以及服务停止和存储刷新。

## 不使用模型账号验证真实服务

[协调回归测试](../../tests/compatibility/coordination/)使用打包后的原生服务、全新资料目录及受控的本地模型。请求经过真实 HTTP 接口，覆盖意图路由、交付验收、汇报可见性、读取授权、中断和回放。请在 Windows x64 上安装 Node.js、Rust MSVC 工具链和桌面依赖。首次执行 `npm run core:setup` 缓存锁定的原生依赖，测量命令会离线编译辅助程序。

~~~powershell
npm run prepare:sidecar
npm run test:compatibility
npm run eval:load -- --screenshots
~~~

截图场景要求一张模拟工单成功，共发出五次本地模型请求。测试会把图片摘要与已归档的浏览器报告核对。会话、运行、执行代次或报告标识任一不匹配时，接口都必须拒绝读取。

### 验证检查点恢复

准备运行时后执行 `node --test --test-concurrency=1 tests/compatibility/runtime/checkpoints.test.mjs tests/compatibility/runtime/terminal-continuation.test.mjs`。每个测试使用独立临时项目、数据库和本机回环模型。

| 操作 | 预期结果 |
| --- | --- |
| 暂停、重启服务并继续 | 保留原运行、代次、消息和已完成操作，不重复执行成功的工具。 |
| 在已确认暂停处取消，或收到服务商明确拒绝 | 仅允许从同一智能体的最新有效检查点显式继续。符合条件的待处理补充消息只应用一次。请求结果未知时仍须阻止重发。 |
| 同一会话的前几轮任务已改动项目 | 从初始工作副本逐次核对文件摘要，各轮变更仍然分开显示。记录断档、夹杂外部改动或授权已被替换时拒绝继续。 |
| 改动文件、授权、任务归属或验收状态 | 拒绝已过期的恢复请求。刷新差异基线不能掩盖文件变化，排队期间的修改也要拦截。不能重新激活已停止的目标或重置耗尽的复核次数。 |
| 预览并确认历史重放 | 保留原记录，按原边界只新建一次运行。授权失效、预览过期、跨会话或超出文件授权范围时须拒绝。 |

如需在桌面操作期间验证取消后继续，可使用[交互浏览器驱动](../../tests/client/helpers/run-mixed-load.mjs)。准备内置服务后执行 `npm run build`，设置 `STUDIO_MIXED_RECOVERY=1` 并运行 `node tests/client/helpers/run-mixed-load.mjs`。在驱动输出的临时目录中，将 `{"action":"start"}` 写入 `command.json`。第一张工单完成两轮浏览器操作后会三次读取不存在的文件，在确认暂停后由驱动取消并继续。等待 `run-state.json` 中五张工单全部结束，再写入 `{"action":"finish"}`。核对已完成操作的标识、进程数和项目文件摘要。服务接受继续请求后，需等工作线程领取才会推进运行版本。这些操作不改变 24 并发负载。

### 复现跨工作区检查

这些 Windows 检查使用本机回环模型、隔离资料目录和真实运行时，保留正常权限检查。先运行 `npm run prepare:sidecar`。以下命令分开执行，避免不同场景共用工作区或记录。

| 命令 | 核对要点 |
| --- | --- |
| `node tests/compatibility/archives/projects.mjs --reference` | 五个项目并行执行，七项要求都需有效证据。归档来源后，依赖它的结论必须失效。 |
| `node tests/compatibility/archives/projects.mjs --reference --mode missing-keyboard` | 把窄屏按键替换为点击，即便最终画面一致也不能结案。 |
| `node tests/compatibility/archives/council.mjs --reference` | 七份只读核对和一份联合发布决定。缺乏支持的引用必须阻止联合结论通过。 |
| `node tests/compatibility/browser/handoff.mjs --reference` | 核查模块交接、接收方和撤销授权。本地页面检查无法证明已经访问另一个服务。 |
| `node tests/compatibility/browser/replay.mjs --reference` | 在真实浏览器中检查桌面、窄屏、触摸操作、存档和故障对照。 |
| `node --test tests/compatibility/runtime/missing-browser-proof.test.mjs` | 仅有核心逻辑测试通过，不能满足明确要求的浏览器交互。 |

`--reference` 使用可复现的样例。要检查某一次历史交付，请查看对应驱动的 `--help` 并提供有权使用的归档。文件缺失、摘要不符时，该对比无效。[真实模型结果](results.zh-CN.md)单独统计。

## 对比负载

先运行 `node evals/runners/runtime.mjs`，核对当前源码与打包的运行时是否一致。[负载驱动](../../tests/benchmarks/workload.mjs)使用独立数据库和真实 Electron 浏览器，本地模型不会访问外部服务商。测试期间保持源码、发行包和主机条件不变。运行时清单摘要发生变化时，样本无效。

| 命令 | 必须观察到的结果 |
| --- | --- |
| `npm run eval:load` | 两个目标各有 14 张工单。先达到 24 个执行名额和 10 个同时等待的模型请求，再释放首批响应。核对 28 个结果的归属、两份浏览器回执、142 次模型请求和每个目标唯一的最终通知。 |
| `npm run eval:load -- --smoke` | 两轮各十张工单，覆盖一次重启、写入竞争和一次限流。重放旧请求不得产生额外调用。 |
| `npm run eval:load -- --endurance` | 执行下方完整的 400 张工单重启回放。 |
| `npm run eval:load -- --day` | 手动开启一天的定时回放，分析最后六小时的资源变化。 |
| `npm run eval:load -- --studio` | 在两个窗口里验证打包产物。请先运行 `npm run desktop:pack`。 |

24 并发场景保持 120 秒业务时限、200 秒驱动进程时限和 8 秒 HTTP 超时。做版本对比时，至少交替执行三对，保留所有失败轮次，先算每轮 P95 再取中位数。单独记录工具失败、超时和数据完整性错误。

- **定位延迟时**，用 `claims` 衡量从任务创建落盘到首个运行事件的时间。`writer_queue` 衡量共享写队列的等待时间。`event_loop` 属于 Node 驱动，`desktop` 属于浏览器宿主。
- **分析内存时**，将 `service_mib` 与 `service_and_browser_peak_mib` 对照。原生采样器约每 50 毫秒同时采集服务和浏览器进程组，`with_driver` 还包含驱动自身占用。工作集求和可能重复计算共享页。查看样本数、`max_gap_ms` 和空闲采样的实际间隔。不能凭一次峰值判断泄漏。
- **退出时**，浏览器必须生成清理回执、在 12 秒内正常退出且进程组无残留。服务停止后，数据库必须通过完整性和外键检查。

### 复现 400 张工单的回放

运行 `npm run eval:load -- --endurance`。每轮验证相同请求重复提交、暂停与继续、一次真实网页检查和九次文档核对。第 20 轮后重启服务。再次提交重启前最后一个请求时，应返回原目标且没有新增调用。完整回放预计产生 1,653 次本地请求，包含 13 次注入的 HTTP 429 限流响应。

按服务进程的生命周期分别比较原生堆分配、已提交内存、SQLite 内存、线程数和句柄数，并核对两次停机前的空闲样本和停机后的数据库检查结果。冒烟、400 工单和全天回放会输出一份独立日志的路径，位于 `.dev/studio-client/tmp`。日志记录时序和资源计数，清理测试资料时保留。

### 判断全天回放结果

仅在机器可持续运行一整天时执行 `npm run eval:load -- --day`。每五分钟安排十张工单，第一轮结束后观察十分钟空闲状态，运行六小时后重启服务和浏览器。至少完成 240 轮且历时满 24 小时才算完整负载。

使用 `node evals/runners/assess.mjs <journal.jsonl>` 只读分析本次或已存档的日志。[趋势分析](../../evals/scoring/replay.mjs)取连续十二个半小时区间，每个区间至少有三次任务全部结束后的采样。采样间隔超过 720 秒、进程发生变化或缺少必要的堆、浏览器进程树数据时均不能通过。

| 退出码 | 含义 |
| --- | --- |
| 0 | 全天负载和资源检查通过。 |
| 1 | 观测到进程私有内存持续增长，还需检查分配来源才能判断是否泄漏。 |
| 2 | 查看返回原因，可能是采样不完整、仅执行了短测或趋势仍不明确。 |

### 验证两个 Studio 窗口

[双窗口负载](../../tests/benchmarks/studio.mjs)在测量前后核对打包后的应用和内置运行时。一个窗口打开 481 条消息与 80,000 行差异，另一个窗口展示 5 个工作区中的 20 张只读工单。测试暂缓 5 个模型响应，执行 24 次可信点击后释放响应，再逐项核对结果。记录屏幕刷新率与帧间隔。展开和加载详情的 P95 上限分别为 60 毫秒和 100 毫秒。每次点击必须恰好有一次所选工单的详情读取返回 HTTP 200。指令查询和加载中的标题都不能代替详情。该测试在屏幕外运行，前台交互需要单独验收。

## 比较开发任务

`node evals/runners/coding.mjs list` 列出六个小型开发项目。只有显式执行 `run` 才会调用已配置的模型，可能产生费用。需要提供回环服务地址、模型引用、全新工作目录、版本标签、测试条件和新的输出文件。[原生评分程序](../../evals/native/src/grade.rs)在只读 Windows 沙箱中独立复核，保留受保护文件变化、缺失结果和取消未确认等情况。使用 `compare` 时，两个报告都要完整，模型、条件和测试组合须一致。

使用 `npm run eval:room -- --direct` 查看[直接会话对照](results.zh-CN.md)的原题。另一个场景 `npm run eval:room -- sundial-0123a` 要求 HyperAgent 在指定目录内派发按容量分配会议室的任务。两条命令都只打印提示词。实模对照使用独立空工作区与新会话，保持原文要求和权限相同。记录实际模型、执行模式、耗时、工具成功率、服务商用量、缓存读取、交付证据和人工干预。分别说明自主收尾与正式验收结论。

### 查看单次运行数据

对有权查看的本地评测数据库执行 `node evals/runners/metrics.mjs --database <文件> --run-id <运行标识>`。[导出程序](../../evals/runners/metrics.mjs)使用只读事务核对选定的运行及其子任务。结果包含用量覆盖情况、重叠等待时长、工具和进程结果、首次验收结论及当前复核记录。未报告的计数保持未知。仅在服务商完整返回输入量和缓存读取量时计算缓存命中率。

文件版本摘要格式错误时，工具在执行前拒绝请求。统计时只算一次失败尝试，不计为改动文件或启动进程。新回执明确标记参数无效。对旧版的结构校验拒绝，导出程序还会核对失败尝试的调用归属、工具名和调用编号，并确认没有下发操作。

若要对照独立检查结果，可附加 `--independent-checks <文件.json>`。文件最多 64 KiB，格式为 `zeek.independent-checks/1`，必须与运行标识、代次和复核快照摘要匹配。每项检查使用独立标识，仅记录实际观察到的结果。导入这些观察值不会修改服务端验收结论。

[Windows 稳定性验证](stability.zh-CN.md) · [会议室实测](results.zh-CN.md) · [多仓批次库存系统实测](stock.zh-CN.md) · [Astra 同模型复验](stock-astra.zh-CN.md) · [Goal 与 Sol 后续复验](stock-closure.zh-CN.md)

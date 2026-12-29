---
status: current
reviewed: 2026-12-30
---

# 如何选择验证范围

[English](README.md) · [使用手册](../README.zh-CN.md)

要验证改动，先按下表选最小范围。修复缺陷时，先用同一个行为复现失败，再修复和复验。自动化检查使用独立资料目录和测试工作区。

[按改动选测试](#按改动选测试) · [前台操作](#验证真实桌面) · [恢复](#验证检查点恢复) · [多工作区](#复现跨工作区检查) · [看实测记录](#查阅历次结果)

## 按改动选测试

| 检查对象 | 在仓库根目录运行 |
| --- | --- |
| 启动入口与架构 | `npm run test:entry` 和 `npm run check:architecture` |
| 客户端界面 | `npm test -- tests/client/hyperagent-message-panel.test.tsx` |
| 上下文分组、视图修订和窗口裁剪 | `npm run core:test -- -p zeekagent-context --test views` |
| 标准与极简工具、续接边界 | `npm run core:test -- -p zeekagent-runtime --test projection` |
| 服务端策略 | `npm run core:test -- -p zeekagent-coordination` |
| 公共接口 | `npm run check:contracts` 和 `npm run test:contracts` |
| 文档 | `npm run test:docs` 和 `npm run check:docs` |
| Windows 运行时 | `npm run prepare:sidecar` 后执行 `npm run test:sidecar` |
| 桌面发行包 | `npm run desktop:pack` 核对构建产物与原生程序 |

**性能回归**请用[服务负载与双窗口](workloads.zh-CN.md)确认并发、超时和测量条件。**真实模型对照**请先看[开发任务指标](metrics.zh-CN.md)。真实提交可能产生费用。

## 验证真实桌面

1. 在[临时资料目录](../guides/studio-development.zh-CN.md#隔离开发和调试)和专用项目中打开历史会话，核对每轮变更。切换语言、主题，缩窄窗口并用键盘操作。
2. 拒绝一次测试审批，断线重连，确认待处理任务仍能找到。退出前核对运行中的操作。
3. 只在可丢弃的测试项目中验证[续接和重放](../guides/recovery.zh-CN.md)。先看检查点预览，再确认对应动作。核对文件、原消息、授权和运行标识。

准备好内置服务后，通过 `npm run test:desktop-live` 运行 Windows 集成测试。测试覆盖关闭窗口后 500 毫秒内隐藏、退出期间再次启动不能重开窗口，以及服务停止和存储刷新。

## 不使用模型账号验证真实服务

[协调回归测试](../../tests/compatibility/coordination/)使用打包后的原生服务、全新资料目录及受控的本地模型。请求经过真实 HTTP 接口，覆盖意图路由、交付验收、汇报可见性、读取授权、中断和回放。请在 Windows x64 上安装 Node.js、Rust MSVC 工具链和桌面依赖。首次执行 `npm run core:setup` 缓存锁定的原生依赖，测量命令会离线编译辅助程序。

每次先准备内置服务，再选所需测试。只改验收逻辑时，可先跑覆盖规划和独立补测。

~~~powershell
npm run prepare:sidecar
$cases = @(
    'tests/compatibility/runtime/coverage-planning.test.mjs'
    'tests/compatibility/runtime/goal-supplement.test.mjs'
)
node --experimental-sqlite --test --test-concurrency=1 @cases
~~~

需要跨场景回归时运行 `npm run test:compatibility`。要单独核对浏览器归档，运行 `npm run eval:load -- --screenshots`。

截图场景要求一张模拟工单成功，共发出五次本地模型请求。测试会把图片摘要与已归档的浏览器报告核对。会话、运行、执行代次或报告标识任一不匹配时，接口都必须拒绝读取。

### 验证检查点恢复

准备运行时后，用下列命令验证检查点恢复与原任务续接。每个测试使用独立临时项目、数据库和本机回环模型。

~~~powershell
$cases = @(
    'tests/compatibility/runtime/checkpoints.test.mjs'
    'tests/compatibility/runtime/terminal-continuation.test.mjs'
)
node --experimental-sqlite --test --test-concurrency=1 @cases
~~~

| 操作 | 预期结果 |
| --- | --- |
| 暂停、重启服务并继续 | 保留原运行、代次、消息和已完成操作，不重复执行成功的工具。 |
| 在已确认暂停处取消，或收到服务商明确拒绝 | 仅允许从同一智能体的最新有效检查点显式继续。符合条件的待处理补充消息只应用一次。请求结果未知时仍须阻止重发。 |
| 同一会话的前几轮任务已改动项目 | 从初始工作副本逐次核对文件摘要，各轮变更仍然分开显示。记录断档、夹杂外部改动或授权已被替换时拒绝继续。 |
| 改动文件、授权、任务归属或验收状态 | 拒绝已过期的恢复请求。刷新差异基线不能掩盖文件变化，排队期间的修改也要拦截。不能重新激活已停止的目标或重置耗尽的复核次数。 |
| 预览并确认历史重放 | 保留原记录，按原边界只新建一次运行。授权失效、预览过期、跨会话或超出文件授权范围时须拒绝。 |

**需要在桌面操作期间验证取消后继续时**，可使用[交互浏览器驱动](../../tests/client/helpers/run-mixed-load.mjs)。

1. 准备内置服务后执行 `npm run build`，在 PowerShell 设置 `$env:STUDIO_MIXED_RECOVERY = '1'`，运行 `node tests/client/helpers/run-mixed-load.mjs`。
2. 在驱动打印的临时目录中，将 `{"action":"start"}` 写入 `command.json`。第一张工单完成两轮浏览器操作后会三次读取不存在的文件。驱动在确认暂停后取消并继续。
3. 等 `run-state.json` 中五张工单全部结束，再写入 `{"action":"finish"}`。核对已完成操作的标识、进程数和项目文件摘要。

服务受理继续请求后，要等工作线程领取才会推进运行版本。此项与 24 并发负载分开执行。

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

## 查阅历次结果

| 关心的问题 | 证据与范围 |
| --- | --- |
| 上下文省了多少，复核还会漏掉什么？ | [Astra 标准、Goal、极简同题对照](harness-runtime.zh-CN.md)比较请求体积、实模结果和独立检查 |
| 接口、检查点与历史数据兼容吗？ | [兼容性矩阵](rust-port.zh-CN.md)区分契约、隔离服务实测与真实记录预览 |
| 满载、重启和双窗口表现如何？ | [Windows 稳定性](stability.zh-CN.md)保留短测、400 张工单和超出目标的交互延迟 |
| 为什么行为正确仍可能受阻？ | [会议室五轮对照](results.zh-CN.md)展示自测、外部 30 项检查与正式结论的差异 |
| 同题的执行方式有何不同？ | [多仓库存首轮](stock.zh-CN.md)涵盖 Terra Goal、Sol 派工与 Astra 极简 |
| 同一模型下两种模式有什么差别？ | [Astra 同模型对照](stock-astra.zh-CN.md)比较交付、用量、性能和缺口 |
| 派工和证据绑定后来怎样了？ | [Goal 与 Sol 后续复验](stock-closure.zh-CN.md)分列实模、隔离副本和修复后回放 |

每份记录只代表其中列出的构建和环境。文档复核日期与测试执行日期分开记录。

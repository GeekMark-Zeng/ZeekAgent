---
status: current
reviewed: 2026-12-27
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
node --test --test-concurrency=1 tests/compatibility/coordination/*.test.mjs
npm run eval:load -- --screenshots
~~~

截图场景要求一张模拟工单成功，共发出五次本地模型请求。测试会把图片摘要与已归档的浏览器报告核对。会话、运行、执行代次或报告标识任一不匹配时，接口都必须拒绝读取。

## 对比负载

先运行 `node evals/runners/runtime.mjs`，核对当前源码与打包的运行时是否一致。[负载驱动](../../tests/benchmarks/workload.mjs)使用独立数据库和真实 Electron 浏览器，本地模型不会访问外部服务商。测试期间保持源码、发行包和主机条件不变。运行时清单摘要发生变化时，样本无效。

| 命令 | 必须观察到的结果 |
| --- | --- |
| `npm run eval:load` | 两个目标各有 14 张工单。先达到 24 个执行名额和 10 个同时等待的模型请求，再释放首批响应。核对 28 个结果的归属、两份浏览器回执、142 次模型请求和每个目标唯一的最终通知。 |
| `npm run eval:load -- --smoke` | 两轮各十张工单，覆盖一次重启、写入竞争和一次限流。重放旧请求不得产生额外调用。 |
| `npm run eval:load -- --endurance` | 执行下方完整的 400 张工单重启回放。 |
| `npm run eval:load -- --studio` | 在两个窗口里验证打包产物。请先运行 `npm run desktop:pack`。 |

24 并发场景保持 120 秒业务时限、200 秒驱动进程时限和 8 秒 HTTP 超时。做版本对比时，至少交替执行三对，保留所有失败轮次，先算每轮 P95 再取中位数。单独记录工具失败、超时和数据完整性错误。

- **定位延迟时**，用 `claims` 衡量从任务创建落盘到首个运行事件的时间。`writer_queue` 衡量共享写队列的等待时间。`event_loop` 属于 Node 驱动，`desktop` 属于浏览器宿主。
- **分析内存时**，将 `service_mib` 与 `service_and_browser_peak_mib` 对照。原生采样器约每 50 毫秒同时采集服务和浏览器进程组，`with_driver` 还包含驱动自身占用。工作集求和可能重复计算共享页。查看样本数、`max_gap_ms` 和空闲采样的实际间隔。不能凭一次峰值判断泄漏。
- **退出时**，浏览器必须生成清理回执、在 12 秒内正常退出且进程组无残留。服务停止后，数据库必须通过完整性和外键检查。

### 复现 400 张工单的回放

运行 `npm run eval:load -- --endurance`。每轮验证相同请求重复提交、暂停与继续、一次真实网页检查和九次文档核对。第 20 轮后重启服务。再次提交重启前最后一个请求时，应返回原目标且没有新增调用。完整回放预计产生 1,653 次本地请求，包含 13 次注入的 HTTP 429 限流响应。

将 JSON 输出保存在临时资料目录之外。按服务进程的生命周期分别比较原生堆分配、已提交内存、SQLite 内存、线程数和句柄数，并核对两次停机前的空闲样本和停机后的数据库检查结果。

### 验证两个 Studio 窗口

[双窗口负载](../../tests/benchmarks/studio.mjs)在测量前后核对打包后的应用和内置运行时。一个窗口打开 481 条消息与 80,000 行差异，另一个窗口展示 5 个工作区中的 20 张只读工单。测试暂缓 5 个模型响应，执行 24 次可信点击后释放响应，再逐项核对结果。记录屏幕刷新率与帧间隔。展开和加载详情的 P95 上限分别为 60 毫秒和 100 毫秒。该测试在屏幕外运行，前台交互需要单独验收。

## 比较开发任务

`node evals/runners/coding.mjs list` 列出六个小型开发项目。只有显式执行 `run` 才会调用已配置的模型，可能产生费用。需要提供回环服务地址、模型引用、全新工作目录、版本标签、测试条件和新的输出文件。[原生评分程序](../../evals/native/src/grade.rs)在只读 Windows 沙箱中独立复核，保留受保护文件变化、缺失结果和取消未确认等情况。使用 `compare` 时，两个报告都要完整，模型、条件和测试组合须一致。

`npm run eval:room -- sundial-0123a` 只打印会议室任务提示词。实模对照使用独立空工作区与新会话，保持原文要求和权限相同。记录实际模型、执行模式、耗时、工具成功率、服务商用量、缓存读取、交付证据和人工干预。分别说明自主收尾与正式验收结论。

[Windows 稳定性验证](stability.zh-CN.md) · [会议室实测](results.zh-CN.md)

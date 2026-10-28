---
status: historical
reviewed: 2026-10-24
---

# Playwright SDK → WebView2 完整链路验收

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


## 验收范围

完成了 SDK 控制链路、正式 `run_browser` 操作账本、图片／页面树产物、质量门禁、回执恢复以及客户端打包验证。在 SDK 链路和原有回归通过后，删除浏览器专用 Playwright MCP 预设，保留通用 MCP。实现见[当前浏览器说明](../../../implementation/core-service/browser-sdk.md)，前置原生可行性证据见[原生探针](webview2-isolation-2026-10-24.md)。

本轮不是一次新的模型 Coding 任务，也不是完整游戏通关评测；复杂游戏测试用于确认实际页面、资源、交互及像素经过新链路正常工作。没有据此宣称整轮 Agent 任务已提速。

## 环境和关键取舍

| 项目 | 实际值与边界 |
| --- | --- |
| 系统 | 本机 Windows 11，原有 MXC 1.0.0／PSEC |
| Playwright SDK | 固定 `playwright-core 1.64.1`，npm 锁文件校验完整性 |
| WebView2 | 系统 Runtime `155.0.4283.62`；私有原生宿主、全新 profile |
| Microsoft 构建依赖 | `Microsoft.Web.WebView2 1.0.3650.58`，固定 NuGet 包 SHA256，MSVC／Windows SDK 编译 |
| 控制连接 | SDK 公开 `ConnectOverCDPTransport` → 匿名 stdio → 原生 COM CDP；没有调试端口 |
| 备用引擎 | 明确指定的 SDK WebKit 27.2／revision 2370；不静默切换 |
| 数据 | 默认 current-10 保持原状，没有清库或改工作区项目文件 |

MXC 文件摘要仍为 `8a6d1db4dd1846981127d9014741be18b094d07be967765dff6754bda1d40259`，`workspace_policy` 的网络、UI、capability、DACL 规则未修改。没有关闭浏览器或外层沙箱，也没有增加 Linux 容器、宿主调试器和输入注入权限。

在每个 WebView2 步骤继续前，父级逐一核对 SDK worker、原生宿主及 WebView2 报告的进程是否属于**同一个确切的所属 Job**，是否为 AppContainer；渲染器还必须具备受限令牌和 Win32k 限制。真正的源目录及默认服务数据目录在复杂页面执行中显式拒绝。

## 接入期间发现的问题及处理

| 实际观察 | 处理和保留的边界 |
| --- | --- |
| 容器内程序连接自己的 127.0.0.1 监听器仍返回 `10013` | 保持网络拒绝。私有命名管道曾成功完成 SDK 握手，但最终采用更直接的公开自定义 transport，删除了临时监听方案 |
| WebView2 显式 Runtime 参数使用斜杠时返回 `0x80070002` | 使用规范化的 Windows 原生路径；没有换成宿主执行 |
| SDK 在导入时捕获了未创建的 AppContainer 临时目录 | 在导入 SDK 前固定 TEMP／TMP／TMPDIR 为所属 scratch，避免首次连接的 mkdtemp 失败 |
| 原生 CDP 连接已有页面，不像浏览器级连接那样重新附着主页面 | 从实际 `Target.getTargetInfo` 获取身份，仅适配主会话信封，原生事件及页面操作直接转发 |
| `Browser.setDownloadBehavior` 被 WebView2 拒绝 | SDK 使用 `noDefaults`，原生 `DownloadStarting` 拒绝下载；下载保护没有取消 |
| 原工具产物还原只识别 MCP 标记及文件名 | 增加通用工具产物标记及文件名，兼容旧 MCP 回执；真实多模态消息和图片成功回读，已完成操作不再启动浏览器 |
| 同名截图覆盖了早一步的文件，控制台超过预览边界后缺少完整记录 | 两项真实测试先复现失败，再改为每步独立截图文件及完整 JSONL 产物。新增超大日志验证：超过文件字节边界明确失败，不能伪称证据完整 |
| 桌面构建无法替换正在使用的旧运行时目录 | 先只读核对默认库仅有 49 个已完成运行，再关闭路径已核对的旧客户端实例并重新构建；没有停止全量测试进程 |

早期测试辅助代码还修正了两处测试假设：`VerificationCheck` 必须声明 stage；带截图的 `ToolMessage.content` 可能为内容块数组。这些是测试辅助代码问题，未把它们算作浏览器运行失败。

## 真实交互、隔离和恢复

正式原生测试覆盖：

- WebView2 和 WebKit 的真实点击／键盘事件，确认 `event.isTrusted` 为 true；刷新后 localStorage 状态仍在。
- 实际 360px PNG，校验文件签名与宽度；源 HTML 和越界 canary 文件执行前后不变。
- 页面请求外部 HTTPS、宿主回环和 `file:` 均失败。页面层结果与前置的原生 Winsock `10013`、文件写入／越界读取错误 `5` 分开看待，不用 CORS 失败冒充内核隔离证明。
- 整批参数有错误时，在创建浏览器之前拒绝，并指出 `calls[n]`；错误断言保留原因，后续点击不执行。
- 导航观察之后取消或超时，保留已收到的页面树，下一步停止，整个所属进程树关闭，临时目录清除。
- 原生宿主在缺少 AppContainer 时立即返回拒绝，未创建 profile 或浏览器。
- 通用 MCP 用独立的本地 stdio 服务实际执行工具并关闭所属进程，不依赖 Playwright MCP 包。
- 通过实际 `run_browser`、固定快照、原生 SDK、产物服务和 SQLite 操作账本执行点击／断言／截图；新建验证包装器再次执行同一逻辑操作，浏览器启动次数仍为 **1**。完整工具消息及图片从持久产物回读成功。
- 新 SDK 回执同样受执行质量门禁约束：只有观察的成功进程不能通过必需的执行检查；包含有效断言的相同回执可以通过。

受控取消／超时保留部分观察，不等同于重建浏览器内存状态。强制中断而没有最终回执时继续按未知结果阻断自动重放，不能伪造成功或自动重放已经发生的操作。

## 复杂港口游戏实测

只读复制已有 `C:/Repos/ZeekTest/mcp-harbor-lab-20261024` 的 7 个明确输入文件至本轮快照；原目录加入执行拒绝列表。两引擎执行完全相同的批次，各含自动导航和 21 个请求动作。

| 指标 | WebView2 | WebKit |
| --- | --- | --- |
| 已完成步骤 | 22 | 22 |
| 成功断言 | 6 | 6 |
| 执行退出码 | 0 | 0 |
| 场景耗时 | 2,403ms | 2,729ms |
| 真实截图 | 桌面、390px 全页 | 桌面、390px 全页 |
| 源文件摘要未变 | 是 | 是 |

交互包括选择玻璃湾、读取真实 Canvas 像素、推进至 `00:10`、键盘暂停／恢复、手动存档、重新加载、继续存档和检查回合显示。桌面与窄屏截图已人工查看，确有海图、船舶、控制、潮位及完整界面；这不是 DOM 替身截图，也没有用字符串断言代替像素生成。

耗时包含该执行器的浏览器创建、真实动作、归属审计、截图导入及清理，不包含模型、源码生成、构建或事先复制输入。两次样例不能代表稳定性能差异，也不能用于推断整个开发任务的耗时。

证据保留在 `.dev/studio-client/reports/playwright-webview2-2026-10-24/`：

- `game-webview2/report.json`、`summary.json`、`desktop.png`、`narrow.png`，以及对应 `game-webkit/`。
- `game-inputs.json`：输入摘要及原目录未变的核对。
- `sdk-native-tests.log`、`receipt-tests.log`、`delivery-tests.log` 等：分阶段真实验证和失败辅助测试的原始记录。
- `bundle-tests.log`、客户端构建和全量回归日志：最终打包／测试证据。一次性探针、临时 profile、额外 npm 副本及复制的游戏快照在检查完后清理，保留正式源码、报告及截图。

## 最终验证结果

| 检查 | 结果 |
| --- | --- |
| 本批一次 CoreService 全量运行 | 4,205 通过、1,158 按环境条件跳过、22 失败；总计 5,385 项，35 分 42 秒 |
| 原 22 项失败的定向复验 | 恢复可选测试依赖后 19 项通过；余下 3 项经测试假设修正后均通过 |
| 最终受影响模块 | SDK／原生隔离、通用 MCP、完整消息还原、回执、质量门禁、预检等 **47 项通过**，包括截图、完整日志及溢出回归 |
| 旧网页工具测试模块 | **10 项通过**，保留会话授权复用／撤销、跨会话产物拒绝及真实自动压缩路径 |
| 打包运行时 | **2 项通过**：打包 SDK 真点击／断言，以及与当前源码一致；旧 browser_mcp 目录不存在 |
| 构建与静态检查 | Node 许可缓存测试通过；TypeScript／Vite、Tauri 桌面构建、732 个服务模块严格 Mypy、全部服务源码和变更测试 Ruff 通过 |
| 正常客户端 | 默认数据目录启动；服务健康为 `ok`、存储 `ready`、无诊断。已有 49 个运行均仍为 succeeded |

初次全量的 16 项失败来自开发安装同步遗漏已有可选 `docker` Python 包；恢复 `--all-extras` 后通过。这些是通用 MCP 的模拟引擎测试，没有启动或引入 Linux 容器。另 3 项在并行负载下超过测试自身的等待窗口，定向串行复验通过，没有增加产品超时或重试预算。

持续复现的 3 项属于旧测试假设：一个仍断言旧的 16 Ki 输入容量，而共享 fixture 已改成 32 Ki；另两个网页测试的假服务把真实自动压缩的 `ConversationSummary` 请求误当业务请求，消耗了一次性工具响应。现在假服务按摘要合同返回结构化结果；原有压缩、任务、权限和去重逻辑都保留，未通过关闭压缩、放宽授权或重复执行来使测试通过。

没有重复整套全量测试；失败后只运行失败节点及变更影响的模块。原始初次失败、复验及最终计数分别保留于 `core-full.xml`、`full-failures-retry.xml`、`fixture-tests.xml`、`web-final.xml`、`final-scoped.xml` 与 `verification-counts.json`，不把分阶段计数相加冒充独立测试总数。额外扫描全测试目录时发现 3 处未改动文件的既有长行；本批变更代码的 Ruff 通过。

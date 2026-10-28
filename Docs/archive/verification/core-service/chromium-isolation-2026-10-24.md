---
status: historical
reviewed: 2026-10-24
---

# Chromium 在 Windows 原生隔离内的启动诊断

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


## 结论与范围

**Chromium 尚未恢复可用，不能把本轮结果称为 Chromium 修复成功。** 已定位固定版本 Chromium 自身沙箱与当前原生隔离环境之间的初始化冲突，并修复排查中发现的两项错误反馈缺陷。当前产品继续使用已验证的官方 Playwright MCP / WebKit。

没有使用 `--no-sandbox`、`chromiumSandbox: false`、允许所有访问的审计模式、放宽 UI/文件/网络权限、修改系统安全设置或宿主执行回退。没有改动或重置开发数据库。

## 复现证据

固定运行时：`@playwright/mcp@0.0.83`，其 Playwright 注册表对应 Chromium `155.0.8059.12 / revision 1247`、WebKit `2368`；MXC `1.0.0`，沿用仓库已校验的二进制。Chromium 二进制只用于本次诊断，不因此被声明为产品可用能力。

所有浏览器实验保持相同边界：只读快照、所属进程的可写 scratch、拒绝外网和宿主回环、隔离 UI、禁止 DACL 增补，原有 Job Object 继续负责进程树终止。

| 实验 | 结果 | 可以得出的结论 |
| --- | --- | --- |
| 官方 MCP，Chromium Headless Shell，显式 `chromiumSandbox: true` | 启动即退出 `0x80000003`，尚未加载测试页 | 可稳定复现，并非页面行为失败 |
| 官方 MCP，完整 Chromium，沙箱开启 | 初始化退出 `0xC0000022` | 不只是 Headless Shell 的特有问题 |
| 将运行文件复制到原本已授权的 scratch，工作目录也置于 scratch | 完整 Chromium 的初始访问拒绝改变，但两种构建仍退出 `0x80000003` | 仅迁移缓存、配置或运行目录不足以解决；未将复制方案投入产品 |
| 在同一个隔离容器内调试自建的空白 Chromium 测试进程 | `ContentMainRunnerImpl::Initialize` 内断言；返回寄存器 `RAX=0xC` | 失败来自 `CreateAlternateDesktop(kAlternateWinstation)` 返回 12 |
| 最小 Windows API 复现 Chromium 所用窗口站访问掩码 `0x80000008` 与降级掩码 `0xA` | `CreateWindowStationW` 均返回空句柄及错误 `5` | 容器中窗口站创建被拒绝；不需要项目页面或模型请求即可复现 |
| 仅改为不继承控制台的启动方式，明确禁止 Job breakaway，并在继续子进程前检查 `IsProcessInJob` | 子进程仍属于 Job；同一初始化断言、相同返回值 12 | 控制台继承不是该失败的解决办法，未将实验启动方式引入产品 |

诊断使用 MXC `captureDenials.mode=block`（拒绝并记录），未使用 `allow` 或 `--audit`。Chromium 断言位置由该固定官方二进制的函数范围、调用分支与同版本源码交叉核对；没有修改二进制或通过调试器改变执行结果。单独的 `0x80000003` 并不能证明任何一次浏览器崩溃都是窗口站问题，因此产品错误摘要不做这种泛化。

证据日志位于 `.dev/studio-client/reports/chromium-isolation-2026-10-24/`：`red-launch.log`、`logging-launch.log`、`native-99364d3a/stdout.log` 和 `native-0eb69ab3/stdout.log`。只保留诊断记录，临时实验程序和运行目录副本在收尾时清理。

对应上游实现与接口：

- [Chromium 沙箱初始化](https://github.com/chromium/chromium/blob/155.0.8059.12/sandbox/policy/sandbox.cc)：开启自身沙箱时必须创建备用窗口站，并检查结果。
- [Chromium 窗口站和桌面创建](https://github.com/chromium/chromium/blob/155.0.8059.12/sandbox/win/src/window.cc)：两次创建均失败时返回 `SBOX_ERROR_CANNOT_CREATE_WINSTATION`。
- [Microsoft CreateWindowStationW](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-createwindowstationw)：窗口站名称、访问掩码及失败返回值。
- [MXC 拒绝记录](https://github.com/microsoft/mxc/blob/v1.0.0/docs/logging-access-denied.md)：`block` 保持边界，`allow` 会削弱边界。

当前已证明的是此固定运行时与本机隔离配置的冲突，不是“Chromium 在所有 Windows 环境都无法运行”。后续安全路线需要上游兼容修复，或另行设计具有等效文件、网络、UI 和恢复边界的隔离后端；不能简单删除桌面保护标志，也不能把 WebKit 成功标成 Chromium 成功。

后续进一步核对了 UI 策略到 Windows PSEC 的映射，并在相同策略下确认：只申请 `WINSTA_READATTRIBUTES=0x2` 时 `CreateWindowStationW` 可返回句柄，但 Chromium 请求的两组权限仍被拒绝，最小私有桌面创建也返回错误 5。因空名称可能打开已有窗口站，不能把只读句柄成功解释为私有窗口站创建成功，也不能笼统说所有窗口站 API 都不可用。公开限制把桌面创建和切换绑定在一起，目前未找到保持边界的局部补丁。[后端方案与影响](../../design/architecture/chromium-isolation-backend.md)明确了现有容器 MCP 的复用范围、候选方案缺口和上线前的安全验收条件；该方案尚未实施。

用户随后明确排除仅为 Chromium 引入 Linux 容器，原候选方案已撤回。后续[WebView2 原生验证](webview2-isolation-2026-10-24.md)在保留现有 PSEC 边界的情况下通过初始化、页面交互、截图、网络／文件拒绝、渲染器沙箱及取消清理。该结果提供 Windows 原生路线的实测依据，不改变本文对独立 Chromium 可执行程序的失败记录，也不表示产品 MCP 已接入 WebView2。

另外检查了 [MXC 最新稳定补丁 v1.0.1](https://github.com/microsoft/mxc/releases/tag/v1.0.1)。在独立诊断目录校验官方 npm 包 SHA512 和微软 Authenticode 签名、确认全部必需隔离能力后，沿用同一策略运行最小窗口站探针；两种访问掩码依旧返回错误 `5`。这不是对 1.0.1 的完整浏览器验收，但说明仅升级该补丁不能消除此必要初始化步骤的拒绝，因此没有把无关升级合入产品。对应 `mxc-1.0.1/result.json`、`probe.json` 和 `manifest.json` 留作证据，诊断二进制与程序清理。

## 本轮实际代码修复

1. 官方 MCP 工具返回 `status=error` 时，原执行器会停止动作，但 `ProcessResult.reason` 仍为 `completed`、顶层 `error` 为空。现在返回明确的错误终止原因和失败步骤摘要，已完成观察仍保留，后续步骤不执行。
2. MCP 子进程初始化失败时，底层 stderr 原先被接收后丢弃，调用方只得到 `Connection closed`。现在由所属通道保留 4 KiB 的诊断尾部，失败报告包含有界摘要，清理完成后仍可读取原因。协议解析、权限检查、取消和进程所有权不变。
3. 启动日志中的退出码会以十六进制出现在简短原因中，详细官方 MCP 响应仍保留。没有新增重试、隐式重连或引擎回退。

## 验证

两项缺陷先用回归测试复现失败，再修改实现。真实 WebKit 的点击、断言、截图持久化、外部访问拒绝、取消清理测试通过。错误摘要另验证字符串及结构化文本两种返回形式，确保不把退出码误判为具体根因。

浏览器相关 10 项与恢复/预检/进程归属/MCP 会话 45 项定向测试通过；747 个源文件的严格 Mypy、改动文件 Ruff、文档索引和相对链接检查通过。未运行全量测试：本次只修改原生浏览器通道的诊断保留与结果归类，已覆盖受影响的真实浏览器和恢复路径，没有修改前端、数据库或权限策略。

客户端构建与真实任务结果见下文。Chromium 仍未通过的结论不因 WebKit 回归通过而改变。

默认客户端 `desktop:build -- --debug --no-bundle` 成功；打包后的真实浏览器原生隔离与源码指纹 2 项 Sidecar 检查通过。Computer Use 确认默认客户端本地服务已连接、已有会话仍在。新会话未设置主模型时，选择已有的 `deepseek-flash` 后提交，未改动 Provider 凭据、默认配置或权限。

真实开发任务通过 Computer Use 发起，目录为 `C:\Repos\ZeekTest\browser-compat-lab-20261024`，运行 `run_6af362b85dd5404b90e2d9d3fd359328`。请求制作可暂停、刷新恢复和键盘操作的离线倒计时反应游戏，并用实际可用浏览器验证结算、存档和 360px 布局。此任务验证 WebKit 和现有交付链路，不能替代 Chromium 的通过证据。

### 真实任务发现的复验调度缺陷

首段运行在 17:04.672 结束为 `failed`，界面显示 `Graph execution failed.`。检查点 `__error__` 明确记录 `AgentTaskContract.task` 超过 32,768 字符：这次不是 Chromium、WebKit、Provider 或 SQLite 崩溃。

第一次验收合同的任务说明已有 29,905 字符，独立上下文为 23,742 字符。复验时，`RunDeliveryContext` 又把已单独提供的实现交接和历史验收报告拼进任务说明；同一报告还在正式复验上下文中完整保留，重复内容使字段越界，子任务尚未派发就失败。

修复采用去重：正式验证只从运行上下文补充原始目标、当前用户修订和源码复用事实；交接仍由专用 handoff 提供，旧报告及修复差异仍由完整复验上下文／原有持久化产物提供。最终交付路径继续读取完整运行历史。没有截掉验收要求，没有提高合同长度上限，也没有引入模型调用或放宽权限。内部生成的合同在派发前校验，异常返回具体字段与安全原因，不带原输入正文、不启动工作 Agent、不变成通用图错误。

回归包含近 30 KiB 的历史报告：先证明原任务失败，再证明复验完成，且完整旧报告仍可从原有产物读取。已有验证任务恢复继续复用其已准入合同，不因升级重写或重复派发。恢复前保存 33 份操作记录的版本／状态／结果摘要及 9 个游戏文件摘要，用于检查实测续跑是否重放。

复验合同、运行目标及恢复边界一组 13 项通过；继续检查交付门禁、完整流水线和子任务回执复用，另一组 33 项通过（包含新增断言后的运行目标测试）。严格 Mypy 检查发现一处诊断 JSON 类型标注问题，修正后该模块通过；其余 746 个模块及 Ruff 已通过。没有运行全量测试，定向覆盖本次涉及的验证调度、回执和交付路径。

### 检查点恢复与最终结果

第二次默认客户端构建成功，打包后浏览器原生隔离与源码指纹 2 项 Sidecar 检查再次通过。通过 Computer Use 在原会话点击“从检查点继续”，沿用同一个运行 ID，没有重新提交开发任务。复验任务 `agent_task_d6bd832d95c24f1aa235f9afedacc4ff` 正常准入，任务说明为 11,097 字符、独立复验上下文为 21,725 字符；最终验收结论为 `passed`，运行于 `2026-10-24T00:35:35Z` 成功结束。

恢复前后只读核对：

- 原工作区 106 个文件的 SHA256 全部不变。
- 已生成的 9 个小游戏文件摘要全部不变，恢复期间没有再做源码修改。
- 原 33 份操作记录的版本、状态、结果摘要全部不变；新增 7 份浏览器验证操作，没有重放已完成写入。
- 核心逻辑的 17 项 Node 测试复用 `process_2cdd8a5f9a53475c84b3849c6004b151` 成功回执；独立验收确认相应依赖文件没有变化，没有为恢复重新执行这组测试。
- Computer Use 确认最后答复为中文，准确写明 WebKit 和验证限制；过程已折叠，9 个修改产物默认显示 3 个。默认客户端和本地服务保持运行。

最终版本的真实 WebKit 证据：

| 验证 | 回执与结果 |
| --- | --- |
| Tab 聚焦盘面、Enter 开始、点击命中、ESC 暂停与恢复、5 回合结算、最佳成绩写入 | `process_9aa1580385304e188bb3c147e6b0ef13`，30 步成功；结算截图 `artifact_3c1bce368e294ceb847abb9af53ac732` |
| 同一场景重新导航模拟刷新、恢复对话框、Space 接受、已完成回合和分数保留 | `process_1a7e2125eb604de580682145da3771d1`，成功；截图 `artifact_5fdebeac96d74b24b458106833dc209f` |
| 360×780 首页、倒数、暂停三态逐元素越界检查 | `process_3b00e58aa1394f1daa07b1df893e9e4b`，三态均 0 个越界元素，`scrollWidth=clientWidth=360`、按钮高 44px；截图 `artifact_f4845578aa0f495ca02d124facd2b431` 等 |
| 成绩标记、说明和主按钮之间的几何间距 | `process_264e5b0cfd864e97b925784933bcc620`，成功，无重叠 |

人工查看了桌面结算与 360px 首页的实际截图，确认深色／金色视觉风格一致、主要控件清晰且没有横向裁切。浏览器验证仍是 WebKit 的视口模拟，不代表 Chromium、Firefox 或真实触屏兼容。独立验收还记录两项非阻塞问题：运行时重建成绩列表时丢失原有可访问名称，以及 README 对截图实际保存在验证产物中的位置表述不准；这两项已在最终答复中如实说明，不能据此称成品没有任何缺陷。

### 耗时与稳定性记录

本次不是同等任务的性能对照，不据此声称提速。整个运行包含一次需修复客户端的中断，活跃时间不包括中间修复、构建和等待恢复的时间。

| 阶段 | 活跃耗时 | 模型调用 |
| --- | ---: | ---: |
| 意图识别 | 6.990 秒 | 1 |
| 首次实现及开发者验证 | 9:42.390 | 29 |
| 首次正式验收 | 3:19.434 | 9 |
| 针对问题补修 | 3:46.147 | 13 |
| 复验（含失败前的 2.234 秒及恢复后的验证） | 4:36.829 | 11 |
| 最终答复 | 7.998 秒 | 1 |

整次运行活跃耗时 **21:47.562**，64 次模型调用，已记录总 Token **5,409,431**（输入 5,251,937，输出 157,494），模型调用区间并集 15:05.011。修复后的恢复部分增加 **4:42.890、12 次模型调用、607,225 Token**，只继续剩余复验和答复；不能把这部分当成整个开发任务的耗时。

73 次工具尝试中 62 次成功、11 次失败；19 份进程回执中 14 份成功、5 份未通过。失败不是都来自浏览器启动：包括首次逻辑断言发现问题、首次验收发现交互缺陷、一次浏览器工具请求超时，以及按已丢失的节点 ID 测量导致的脚本错误。重复拼错文件摘要及错误的场景入口也被原有检查拒绝；没有为提高成功率放松这些检查。首轮验收确实发现缺陷，修复后复验通过，质量门禁没有跳过。

只读汇总与核对记录保留在 `.dev/studio-client/reports/chromium-isolation-2026-10-24/final-metrics.json` 和 `recovery-audit.json`。本轮代码提交 `2d23665`（浏览器诊断保留）及 `8f01073`（复验合同去重）；后续仅补充文档，不需再次重建已包含两项修复的客户端。

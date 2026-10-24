---
status: current
reviewed: 2026-10-24
---

# Chromium 在 Windows 原生隔离内的启动诊断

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

另外检查了 [MXC 最新稳定补丁 v1.0.1](https://github.com/microsoft/mxc/releases/tag/v1.0.1)。在独立诊断目录校验官方 npm 包 SHA512 和微软 Authenticode 签名、确认全部必需隔离能力后，沿用同一策略运行最小窗口站探针；两种访问掩码依旧返回错误 `5`。这不是对 1.0.1 的完整浏览器验收，但说明仅升级该补丁不能消除此必要初始化步骤的拒绝，因此没有把无关升级合入产品。对应 `mxc-1.0.1/result.json`、`probe.json` 和 `manifest.json` 留作证据，诊断二进制与程序清理。

## 本轮实际代码修复

1. 官方 MCP 工具返回 `status=error` 时，原执行器会停止动作，但 `ProcessResult.reason` 仍为 `completed`、顶层 `error` 为空。现在返回明确的错误终止原因和失败步骤摘要，已完成观察仍保留，后续步骤不执行。
2. MCP 子进程初始化失败时，底层 stderr 原先被接收后丢弃，调用方只得到 `Connection closed`。现在由所属通道保留 4 KiB 的诊断尾部，失败报告包含有界摘要，清理完成后仍可读取原因。协议解析、权限检查、取消和进程所有权不变。
3. 启动日志中的退出码会以十六进制出现在简短原因中，详细官方 MCP 响应仍保留。没有新增重试、隐式重连或引擎回退。

## 验证

两项缺陷先用回归测试复现失败，再修改实现。真实 WebKit 的点击、断言、截图持久化、外部访问拒绝、取消清理测试通过。错误摘要另验证字符串及结构化文本两种返回形式，确保不把退出码误判为具体根因。

浏览器相关 10 项与恢复/预检/进程归属/MCP 会话 45 项定向测试通过；747 个源文件的严格 Mypy、改动文件 Ruff、文档索引和相对链接检查通过。未运行全量测试：本次只修改原生浏览器通道的诊断保留与结果归类，已覆盖受影响的真实浏览器和恢复路径，没有修改前端、数据库或权限策略。

后续客户端构建与真实任务结果在本记录中补充。Chromium 仍未通过的结论不因 WebKit 回归通过而改变。

默认客户端 `desktop:build -- --debug --no-bundle` 成功；打包后的真实浏览器原生隔离与源码指纹 2 项 Sidecar 检查通过。Computer Use 确认默认客户端本地服务已连接、已有会话仍在。新会话未设置主模型时，选择已有的 `deepseek-flash` 后提交，未改动 Provider 凭据、默认配置或权限。

真实开发任务通过 Computer Use 发起，目录为 `C:\Repos\ZeekTest\browser-compat-lab-20261024`，运行 `run_6af362b85dd5404b90e2d9d3fd359328`。请求制作可暂停、刷新恢复和键盘操作的离线倒计时反应游戏，并用实际可用浏览器验证结算、存档和 360px 布局。此任务验证 WebKit 和现有交付链路，不能替代 Chromium 的通过证据。

### 真实任务发现的复验调度缺陷

首段运行在 17:04.672 结束为 `failed`，界面显示 `Graph execution failed.`。检查点 `__error__` 明确记录 `AgentTaskContract.task` 超过 32,768 字符：这次不是 Chromium、WebKit、Provider 或 SQLite 崩溃。

第一次验收合同的任务说明已有 29,905 字符，独立上下文为 23,742 字符。复验时，`RunDeliveryContext` 又把已单独提供的实现交接和历史验收报告拼进任务说明；同一报告还在正式复验上下文中完整保留，重复内容使字段越界，子任务尚未派发就失败。

修复采用去重：正式验证只从运行上下文补充原始目标、当前用户修订和源码复用事实；交接仍由专用 handoff 提供，旧报告及修复差异仍由完整复验上下文／原有持久化产物提供。最终交付路径继续读取完整运行历史。没有截掉验收要求，没有提高合同长度上限，也没有引入模型调用或放宽权限。内部生成的合同在派发前校验，异常返回具体字段与安全原因，不带原输入正文、不启动工作 Agent、不变成通用图错误。

回归包含近 30 KiB 的历史报告：先证明原任务失败，再证明复验完成，且完整旧报告仍可从原有产物读取。已有验证任务恢复继续复用其已准入合同，不因升级重写或重复派发。恢复前保存 33 份操作记录的版本／状态／结果摘要及 9 个游戏文件摘要，用于检查实测续跑是否重放。

复验合同、运行目标及恢复边界一组 13 项通过；继续检查交付门禁、完整流水线和子任务回执复用，另一组 33 项通过（包含新增断言后的运行目标测试）。严格 Mypy 检查发现一处诊断 JSON 类型标注问题，修正后该模块通过；其余 746 个模块及 Ruff 已通过。没有运行全量测试，定向覆盖本次涉及的验证调度、回执和交付路径。

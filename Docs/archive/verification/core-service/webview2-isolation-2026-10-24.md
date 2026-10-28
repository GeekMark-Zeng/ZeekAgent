---
status: historical
reviewed: 2026-10-24
---

# WebView2 在现有 Windows 隔离策略内的可行性验证

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> 本页属于正式接入前的原生可行性阶段。当前 SDK／WebView2 产品链路已完成，参见[正式验收](playwright-webview2-2026-10-24.md)。下文“尚未接入”等表述仅描述当时的验证范围。

## 结论与范围

**最小可行性验证通过。** WebView2 可在现有 MXC／PSEC 策略下启动并完成真实页面交互、刷新存储恢复、截图及 360px 布局检查。浏览器、渲染器和辅助进程均在同一个所属 Job 和 AppContainer 内；渲染器使用受限令牌且开启 Win32k 系统调用限制，进程参数没有关闭沙箱的标志。

结果支持优先采用 Windows 原生 WebView2 路线。按照用户要求，不为 Chromium 引入 Linux 容器，也不迁移 Electron。之前的[Linux 候选后端方案](../../design/architecture/chromium-isolation-backend.md)已撤回。

本轮只有独立诊断程序和文档，没有修改客户端、`run_browser`、MCP 配置、数据库或权限实现。现有工具默认仍为 WebKit。测试通过不能表述为产品已经支持 WebView2，也不能表述为先前独立 Chromium 可执行程序的启动故障已经修好。

## 固定环境

| 项目 | 实际值 |
| --- | --- |
| 系统 | 本机 Windows 11 Pro，构建 26300.9711 |
| 隔离执行器 | 仓库固定 MXC 1.0.0，SHA256 `8a6d1db4dd1846981127d9014741be18b094d07be967765dff6754bda1d40259` |
| WebView2 Runtime | 已安装的 Microsoft Runtime `155.0.4283.62`，通过显式运行时目录选择，不共享现有客户端实例 |
| Runtime 签名 | Authenticode Valid，Microsoft Corporation |
| Runtime 主程序 SHA256 | `93acbcad0b6f390ae1ce6a1dbf1e09e165520a7f1196eb22323afa64a9bba96b` |
| SDK | `Microsoft.Web.WebView2 1.0.3650.58`，与当前客户端 `webview2-com-sys 0.38.2` 对应版本一致 |
| 编译 | 本机 MSVC 14.51，Windows SDK 10.0.26100.0；原生 Win32／COM 小程序，不引入新的 .NET 或产品依赖 |

SDK 仅从官方 NuGet 包提取头文件；加载器使用现有 Cargo 缓存中匹配版本的静态库。下载、编译和所有输入／输出仅在 `.dev/studio-client/reports/webview2-isolation-2026-10-24/` 内。没有安装或升级系统运行时。

## 隔离边界

策略由现有 `workspace_policy()` 生成，网络、UI、禁止 DACL 回退等设置保持原值：

- `processContainer.ui.isolation=container`，`desktopSystemControl=false`、`systemSettings=none`、`ime=false`。
- `ui.disable=false`，允许程序正常初始化 Win32k；剪贴板及宿主输入注入仍禁用。
- 外部网络、入站及宿主回环全部 `deny`，不增加 capability。
- 源输入只读，只有本次 scratch 可写；真实 ZeekTest 工作区和开发数据目录显式拒绝。
- 按既有 `runtime_paths` 的依赖授权方式，只增加所选可信 WebView2 版本目录的精确只读路径，没有授权整个 Program Files、用户目录或磁盘。
- `allowDaclMutation=false`。没有修改用户、Runtime 或系统对象的 ACL，没有设置沙箱关闭标志，也没有改变 Windows 安全配置。

每次执行都使用全新 scratch 和用户数据目录。探针创建隐藏的私有 Win32 窗口，不读取或控制客户端窗口；WebView2 禁用页面的宿主对象与 WebMessage，拒绝权限请求及新窗口。所有浏览器子进程继承外层进程树约束。

页面通过 WebView2 虚拟主机映射访问只读快照，固定入口为 `https://preview.zeek.invalid/index.html`。交互使用原生 `CallDevToolsProtocolMethod`，没有开放远程调试端口、宿主浏览器服务或浏览器网络例外。用于负向测试的短期本机监听器不承担浏览器控制或内容传输，测试结束即关闭。

## 通过的真实行为

| 检查 | 证据与结果 |
| --- | --- |
| 环境和控制器创建 | 原生 COM 单线程初始化、WebView2 环境和控制器回调全部成功，Runtime 回报版本 155.0.4283.62 |
| 鼠标交互 | CDP `Input.dispatchMouseEvent` 按下／释放，页面计数从 0 到 1，`event.isTrusted=true` |
| 键盘交互 | CDP `Input.dispatchKeyEvent` 发送 K，页面计数从 1 到 2，`event.isTrusted=true` |
| 刷新与存档 | 调用原生 `Reload()`，DOM 与 localStorage 的计数均保持 2；没有写入现有客户端的存储 |
| 桌面截图 | 原生 `CapturePreview` 生成有效 PNG，640×480，12,108 字节；人工查看确认有实际页面与计数内容 |
| 窄屏 | 360×780，文档宽度为 360，按钮至少 44px；有效截图 12,324 字节，人工查看无横向裁切 |
| 只读输入保护 | 原生 `CreateFileW` 请求源 HTML 的写权限，返回错误 5；程序未尝试覆盖源文件，执行前后摘要一致 |
| 越界读取保护 | 原生 `CreateFileW` 读取本次诊断的独立禁读 canary，返回错误 5；不需要读取真实私人文件来验证 |
| 宿主回环保护 | 外层临时监听器确实处于监听状态，隔离程序调用 Winsock 连接时返回 `WSAEACCES=10013`，避免把“端口没有监听”误当隔离成功 |
| 页面外部访问 | 页面请求外部 HTTPS、宿主回环和 `file:` 均失败；这类页面结果与原生负向探针分别记录，不能单靠 CORS 结果证明系统隔离 |
| 精确进程归属 | 父级使用自己的 Job 句柄逐一核对 WebView2 报告的 PID，不只检查“属于任意 Job”；完整页面阶段的 5 个进程均匹配 |
| 沙箱状态 | 浏览器／渲染器／GPU／辅助进程均为 AppContainer；渲染器受限令牌为 true，`DisallowWin32kSystemCalls=true`；实际参数无 `--no-sandbox`、`--disable-gpu-sandbox` 或 `--disable-setuid-sandbox` |
| 正常收尾 | 所属 Job 的 `ActiveProcesses=0`，只读输入未变 |
| 强制取消 | 页面加载后通过所属执行器终止完整 Job，`ActiveProcesses=0`，只读输入未变 |

WebView2 默认网络服务的命令行包含 `--service-sandbox-type=none`；该进程仍通过本轮逐进程核对，处于外层 PSEC／AppContainer 和所属 Job 内。测试没有增加这个参数，也没有把它误写为“每个辅助进程都启用了与渲染器相同的内部沙箱”。渲染器状态由令牌和实际缓解策略单独核实。

可行性验证分步进行：先验证初始化，再验证进程归属，随后运行完整页面和取消场景。早期辅助脚本因 PyWin32 未导出 `TokenIsAppContainer` 常量而主动中止，改用已核实的 Win32 API 后通过；这是诊断工具兼容问题，不能计为 WebView2 启动失败。编译阶段也修正了一处 C++ 原始字符串定界错误，未将编译失败混同为运行时兼容失败。

## 原始证据与耗时

目录 `.dev/studio-client/reports/webview2-isolation-2026-10-24/` 保留：

- `final-scenario/result.json`：最终正常场景的原始事件、实际进程参数、归属核对及清理结果。
- `final-cancellation/result.json`：最终取消场景的原始核对与清理结果。
- 各次实际策略、stdout／stderr、编译日志、SDK 来源摘要；早期失败辅助脚本的记录也保留。
- `assessment.json`：从实际结果重新断言的 17 个检查点，全部通过；这不是 17 个产品单元测试。
- `screenshots/desktop.png`、`screenshots/narrow.png`：选定的实际截图，保留摘要。临时探针、SDK 副本、可执行程序和各次 profile 在进程终止后清理。

最终样例场景耗时 1,562ms；取消场景到清理耗时 1,266ms。这些数字包含诊断核对、不包含编译，只能说明小样例的可行性，不能用来推断完整开发任务或正式 MCP 接入后的交付耗时。

## 恢复与后续边界

本轮没有在生产账本中创建 WebView2 操作，因此**尚未验证 WebView2 经 `run_browser`、MCP 和生产检查点的完整恢复闭环**。已有 WebKit 的真实交互／隔离、取消清理、已完成回执复用回归共 **4 项通过**，这些保障没有被替换。

若后续正式接入，范围应限定于 Windows 原生浏览器执行层：

1. 复用现有固定快照、场景准入、操作 ID、进程回执、截图产物与检查点，不新增工作区模式或容器平台。
2. 使用独立 WebView2 运行环境和数据目录；不把生成页面放进 Studio 主界面使用的 WebView，不暴露 Tauri IPC 或宿主对象。
3. 明确官方 MCP 接入与原生 CDP 桥接的取舍；本轮只验证原生控制 API，不能声称 Playwright MCP 已完成 WebView2 适配。
4. 引擎／Runtime／策略身份进入回执匹配，旧 WebKit 证据继续保留，但不冒充 WebView2 的结果。
5. 正式接入后再验证服务重启、未知结果、恢复不重放、截图持久化及复杂真实任务。

本轮不重建客户端：产品源代码及依赖未变，运行中的客户端仍是上一轮已验证版本。未运行全量测试，验证集中于本次独立原型与原有浏览器／恢复回归。

## 官方依据

- [Win32 WebView2 初始化示例](https://learn.microsoft.com/microsoft-edge/webview2/get-started/win32)。
- [WebView2 用户数据目录](https://learn.microsoft.com/microsoft-edge/webview2/concepts/user-data-folder)、[安全开发要求](https://learn.microsoft.com/microsoft-edge/webview2/concepts/security)。
- [WebView2 进程信息与生命周期](https://learn.microsoft.com/microsoft-edge/webview2/concepts/process-model)、[GetProcessInfos](https://learn.microsoft.com/microsoft-edge/webview2/reference/win32/icorewebview2environment8)。
- [原生 CDP 与 CapturePreview](https://learn.microsoft.com/microsoft-edge/webview2/reference/win32/icorewebview2)、[进程缓解策略查询](https://learn.microsoft.com/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocessmitigationpolicy)、[Win32k 限制字段](https://learn.microsoft.com/windows/win32/api/winnt/ns-winnt-process_mitigation_system_call_disable_policy)。

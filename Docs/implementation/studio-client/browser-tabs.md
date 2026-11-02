---
status: current
reviewed: 2026-11-02
---

# 内嵌浏览器标签页

## 用户入口

会话工具栏的“面板布局 → 浏览器”打开普通网页标签页。地址栏输入 HTTP／HTTPS 地址后按 Enter 导航；未写协议的域名默认补 HTTPS，localhost／回环开发地址默认补 HTTP。不把输入自动发送到搜索引擎。地址栏旁提供后退、前进、刷新／停止和新建标签页；每个浏览器停靠标签对应一个真实 Chromium 页面，可独立切换、关闭、拖动、拆分或浮动，不能停靠进固定主会话。网页标题成为对应标签标题，长标题按固定宽度省略。

普通页面不要求先运行开发任务或连接模型。新的窗口链接转成受控的浏览器标签，不创建带 Node 权限的外部 Electron 窗口。新建标签放在当前工具组开头，避免窄面板将刚打开的活动标签挤进溢出菜单。最多同时保留 32 个用户浏览标签，防止网页弹窗无限创建 renderer；这不是智能体 Token 或任务预算。

“面板布局 → 验证预览”保留智能体的固定快照场景、原始视口滚动、后台执行、步骤边界后的手动检查和最后截图。普通浏览器与验证预览有不同图标及独立身份；地址栏不能导航验证页面，浏览记录不能成为质量通过证明。完整验证边界见[固定快照浏览器](../core-service/browser-sdk.md)。

## 状态和生命周期

每个普通标签持有独立 WebContentsView、导航历史和加载状态。同一应用周期内，用户标签共享专用的非持久 Session，支持同站点常规 Cookie／存储；该 Session 与 Studio、智能体验证及系统浏览器分离。刷新保留当前浏览会话，切到其他工具或设置时隐藏原生表面，不主动刷新、重新导航或重建页面。

布局恢复只保存经过验证的面板身份和几何，不保存网页地址、标题或页面参数。重新启动应用恢复为空白浏览标签，不自动访问上次网页；当前页的表单、Cookie 和历史不导入智能体检查点。关闭单个标签只关闭其页面，退出应用关闭全部用户页面并清空专用 Session。智能体已完成操作、未知结果和检查点的恢复机制不变。

网页表面使用与验证预览共用的几何观察钩子：仅可见面板订阅尺寸及遮挡变化，拖动停靠、应用弹窗或 Toast 覆盖时隐藏原生表面，解除后恢复同一页面。原生矩形必须位于所属窗口内容区。隐藏后将仍持有的键盘焦点归还 Studio，避免输入落到不可见网页。Studio 主文档重载、renderer 退出或销毁时，宿主同样隐藏用户网页，即使 React 没有机会执行卸载清理也不能遮住恢复界面；重新展示原页不重放导航。

## 权限边界

用户浏览允许正常网页网络访问，其权限不授予智能体的固定快照执行。所有用户页显式启用 renderer sandbox、context isolation、webSecurity，禁用 Node、worker Node、子 frame Node、Studio preload、DevTools 及 webview。可信 Studio 主 frame 才能调用浏览 IPC，网页拿不到 `zeekDesktop`、服务配对密钥、SDK 或任意脚本执行入口。Session 权限和下载默认拒绝，不绕过证书或浏览器安全检查。

地址栏、页面导航、重定向、新窗口和资源请求均经过宿主准入。拒绝宿主文件、`studio:`、`javascript:`、任意系统协议及固定验证源；资源中的常规 data／blob 按网页语义处理，不允许作为地址栏网页打开。已连接的 ZeekAgent 服务 origin 不得成为浏览目的地；本机服务使用的专属端口同时拒绝别名、WebSocket 或 DNS 重绑定入口，仍可访问其他端口的本地开发站点。服务连接变化时追加保护原有服务身份。端口保护也适用于显式或隐式的 80／443；如果把服务配置在这些通用端口，对应端口的普通网站同样会被拒绝，因此正常开发服务使用专属回环端口。

此版本提供基本网页浏览和多标签能力，不提供浏览器扩展、密码管理或下载管理。权限申请不会自动批准；浏览器浏览行为不被登记为智能体文件写入、验证断言或已完成操作。

## 实现位置与通信

| 代码 | 职责 |
|---|---|
| `StudioClient/desktop/browser/tabs.ts` | 用户页面、独立 Session、网络准入、导航、弹窗归属及退出清理 |
| `StudioClient/desktop/browser/tab-contract.ts` | 标签身份、地址、矩形和具名请求的共享纯合同，拒绝额外参数 |
| `StudioClient/desktop/shared/bridge.ts`、`preload/index.ts` | 可选 `browsing` 接口和状态／新标签事件，不暴露原始 IPC |
| `StudioClient/desktop/ipc/host.ts`、`validation.ts` | 固定 Studio 主 frame 鉴权、请求校验和服务地址保护 |
| `StudioClient/src/features/browser/BrowserPanel.tsx` | 地址栏、加载／错误与单个普通标签的控制 |
| `StudioClient/src/features/browser/VerificationBrowserPanel.tsx` | 原有智能体场景预览与接管，不提供普通 URL 导航 |
| `StudioClient/src/features/browser/use-browser-surface.ts` | 两种页面共用的原生表面尺寸、遮挡及拖动协调 |
| `StudioClient/src/features/docking` | 可重复的 `browser:<UUID>` 面板、标题、关闭和受限布局恢复 |

协议仍为版本 1，握手增量声明 `browser-tabs-v1`，与 `browser-preview-v1` 分开。`browsing.request` 只接受 state／create／navigate／back／forward／reload／stop／display／close。状态事件仅传递标题、地址、加载和历史可用性；新窗口事件只携带已由宿主创建的用户标签 ID。用户标签 ID 不能代替验证执行 ID，反之亦然。宿主校验后才调用公开 Electron API，不向服务端增加浏览工具、持久表或路由，开发数据库不变。

Electron 官方公开 API：[WebContentsView](https://www.electronjs.org/docs/latest/api/web-contents-view)、[NavigationHistory](https://www.electronjs.org/docs/latest/api/navigation-history)。安全配置依据[Electron 安全指南](https://www.electronjs.org/docs/latest/tutorial/security)核对；正式验证与真实界面范围按本批[验收记录](../../archive/verification/studio-client/browser-tabs-2026-11-02.md)记载，不以实现说明代替实测。

另通过 Computer Use 提交双关港口装箱游戏的真实开发任务，检查集成 Chromium 的键盘、指针、窄屏、暂停、撤销、存档刷新和结束截图，并在重建后从同一检查点继续。任务发现的问题、源代码补修、耗时限制和恢复身份核对见[真实开发记录](../../archive/verification/studio-client/chromium-real-task-2026-11-02.md)；普通浏览多标签与自动验证仍采用各自的权限和证据边界。

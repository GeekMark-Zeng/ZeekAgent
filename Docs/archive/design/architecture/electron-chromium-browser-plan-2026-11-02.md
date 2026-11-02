---
status: historical
reviewed: 2026-11-02
---

# Electron Chromium 内嵌浏览器验证：设计与实施计划

> 此文保存实施前计划，现行行为见[浏览器实现](../../../implementation/core-service/browser-sdk.md)。实际证据、发现的问题和尚待人工验收项见[本轮记录](../../verification/core-service/electron-chromium-2026-11-02.md)；下方计划清单不是全部已通过的声明。

## 1. 文档状态与实施前提

本文是尚未实施的目标设计及分阶段修改方案。当前产品仍使用固定 Playwright SDK、Windows WebView2 默认后端和显式 WebKit 后端；现行行为以[浏览器实现说明](../../../implementation/core-service/browser-sdk.md)为准。编写本文不等于已修改代码、已通过 Electron 浏览器验证，或已获得更改安全基线的授权。

用户目标是优先使用 Chromium，智能体进行 Web 验证时能够在 Electron 客户端实时预览，也能收起预览继续后台执行，尽量复用现有机制并减少维护代码。目标方案采用 **Electron 内置 Chromium + 独立 WebContentsView + 现有 Playwright 动作层 + 页面定向 CDP 适配**。

原生内嵌会改变现有浏览器宿主的安全模型。Electron 的受信任主进程不属于目前单次验证的 AppContainer／PSEC 进程树；独立 Session 和渲染器沙箱不能证明原有整树隔离等价。本文要求先形成明确的安全差异评审和实验证据，再决定是否允许正式切换。不能通过跳过旧检查、关闭沙箱、扩大默认网络／文件权限或伪造安全字段完成迁移。如果原有整树隔离必须逐项原样保留，本方案的原生内嵌目标应停止推进，另行评审独立受限 Chromium 加画面传输路线，不把后者混入本次默认实现。

## 2. 目标、范围与完成标准

| 用户目标 | 本方案的实现要求 | 验收依据 |
|---|---|---|
| 优先 Chromium，摆脱 WebView2 绑定 | 桌面默认浏览器执行使用 Electron 实际携带的 Chromium | 干净安装中不依赖 WebView2 Runtime；回执记录真实版本 |
| 实时看到验证过程 | 内嵌视图呈现智能体正在操作的同一个页面 | 页面实例、操作身份、输入快照一致，不另开第二份页面冒充 |
| 可放在后台 | 收起面板、切换标签或最小化后，场景仍按确定语义执行 | Canvas、定时器、输入与存档在前后台对照通过 |
| 尽量减少代码 | 复用动作、等待、断言、快照、账本及上下文投影 | 删除被替代宿主，不维护第二套动作全集 |
| 保留质量与恢复保障 | 真正的断言和持久回执决定通过，完成操作优先复用 | 原质量门禁、未知结果协调和恢复回归通过 |
| 前后端职责清楚 | CoreService 决定授权和结算；桌面提供可选浏览器执行能力 | Python 模块不导入 Electron、不直读客户端状态文件 |
| 不覆盖项目文件 | 验证加载固定输入，运行数据写入所属私有目录 | 工作区摘要前后相同，路径逃逸测试拒绝 |

第一版面向已授权的本地项目固定快照验证，不扩展成任意上网、登录个人网站、浏览器插件、下载管理器或文件管理器。外部页面、上传、真实后台服务的联网测试继续需要明确能力设计与权限，不能因嵌入 Chromium 自动开放。

保留现有 WebKit 作为显式的可选兼容性后端，不把它包装成 Chromium，不在 Electron 不可用时静默切换引擎。独立 CoreService 没有已配对桌面宿主时，应明确报告 Chromium 桌面能力不可用；其余服务和显式 WebKit 路径保持独立。首版不增加一个仅用于填补此条件的独立 Electron Worker。

## 3. 当前代码核对与变化边界

以下路径均相对仓库根目录。当前 Python 源码位于 `CoreService/src/`，由打包配置映射为 `zeekagent`，不存在额外的磁盘 `src/zeekagent/` 目录。

| 现有位置 | 当前职责 | 目标处理 |
|---|---|---|
| [domain/browser_tools.py](../../../../CoreService/src/domain/browser_tools.py) | 场景、动作白名单、引擎选择和输入规则 | 增加 Chromium 请求语义；保留严格预检与实际断言 |
| [domain/browser_revisions.py](../../../../CoreService/src/domain/browser_revisions.py) | 已有场景的局部参数修订 | 保留所属 Run／Invocation／generation 和引擎一致性 |
| [agent/runtime/browser_tools.py](../../../../CoreService/src/modules/agent/internal/runtime/browser_tools.py) | 复用固定输入验证、操作和证据发布 | 经公开端口选择执行后端，不直接连接 Electron |
| [browser_sdk_process.py](../../../../CoreService/src/modules/capabilities/browser/internal/integrations/browser_sdk_process.py) | NativeStdio 场景执行、步骤收集和产物发布 | 分离公共结算与本地进程执行；新增桌面宿主适配 |
| [browser_sdk_runtime.py](../../../../CoreService/src/modules/capabilities/browser/internal/integrations/browser_sdk_runtime.py) | SDK、系统 WebView2 定位、环境指纹 | 分离动作 Schema、共享资产和后端指纹 |
| [browser_sdk_capability.py](../../../../CoreService/src/modules/capabilities/browser/internal/integrations/browser_sdk_capability.py) | 真实浏览器能力预检 | 按实际宿主版本和策略指纹检查 Chromium 能力 |
| `browser_security.py`（历史路径，实施时已移除） | 以所属 Job 句柄核对 WebView2 进程树和令牌 | 旧安全证明只适用于旧后端；新后端使用独立、如实的证据模型 |
| [browser_sdk/launch.cjs](../../../../CoreService/src/builtin/browser_sdk/launch.cjs) | 单次 Node worker、场景循环、步骤确认 | 提取可注入依赖的公共场景执行函数，保留 WebKit CLI 包装 |
| [actions.cjs](../../../../CoreService/src/builtin/browser_sdk/actions.cjs)、[observations.cjs](../../../../CoreService/src/builtin/browser_sdk/observations.cjs)、[schemas.json](../../../../CoreService/src/builtin/browser_sdk/schemas.json) | 实际动作、断言、观察和参数校验 | 继续作为唯一源码，不向 Electron 复制另一份实现 |
| [preview.cjs](../../../../CoreService/src/builtin/browser_sdk/preview.cjs) | 从固定快照提供 HTTPS 资源并拒绝外部请求 | 去除依赖进程级环境变量的资源根，改为每个场景的受限资源读取接口 |
| `webview2.cjs`（历史路径，实施时已移除）、`native/host.cpp`（历史路径，实施时已移除） | COM 宿主和 CDP 管道适配 | 新后端通过验收后删除 |
| [desktop/main/window.ts](../../../../StudioClient/desktop/main/window.ts) | 已使用 BaseWindow 和 WebContentsView 承载 Studio | 加入独立的预览视图，不复用 Studio 的 WebContents 或 preload |
| [desktop/shared/bridge.ts](../../../../StudioClient/desktop/shared/bridge.ts)、[desktop/ipc/host.ts](../../../../StudioClient/desktop/ipc/host.ts) | 具名、安全的 renderer 到宿主调用 | 只增加预览显示、布局、接管等 UI 意图，不开放 CDP 或浏览器脚本 |
| [desktop/transport/http.ts](../../../../StudioClient/desktop/transport/http.ts)、[desktop/transport/sse.ts](../../../../StudioClient/desktop/transport/sse.ts) | 可信桌面宿主的 HTTP／SSE | 复用解析和背压，增加专用宿主身份与浏览器控制契约 |
| [ConversationPage.tsx](../../../../StudioClient/src/features/conversation/ConversationPage.tsx)、[docking/layout.ts](../../../../StudioClient/src/features/docking/layout.ts) | 主会话与检查器内容、布局 | 增加浏览器检查器，保留主会话不可停靠规则 |

当前 CDP 已通过 `chromium.connectOverCDP(transport, { noDefaults: true })` 使用；本次不是重新发明自动化协议。当前主客户端也已使用 `WebContentsView`，无需迁移客户端框架。当前 HTTP 中间件主要检查回环、Host 和 Origin，**尚不存在本文需要的浏览器宿主身份认证**，不能把本机连接或现有启动 nonce 当作新的高权限执行凭据。

## 4. 目标架构与职责

```mermaid
flowchart TB
    A[主智能体 / 已准入的子智能体] --> B[CoreService: run_browser]
    B --> C[执行准入、固定快照、操作和进程记录]
    C --> P[BrowserExecutionPort]
    P --> H[配对的桌面浏览器宿主]
    P --> W[显式 WebKit 本地后端]
    H <-->|专用 HTTP / SSE 场景协议| E[Electron BrowserHost]
    E --> R[共享 Playwright 场景执行函数]
    R <-->|进程内定向 CDP 适配| V[独立 Chromium WebContents]
    V --> U[同一个 WebContentsView: 可见 / 后台]
    UI[React 浏览器面板] -->|具名 IPC: 展示、布局、接管| E
    E -->|逐步结果、所属产物| C
    C --> Q[持久回执、质量门禁、恢复]
```

为了减少代码和消息往返，目标是把**已校验的场景**交给桌面 BrowserHost 执行，并按步骤确认结果。Playwright 与页面 CDP 之间的高频消息留在 Electron 宿主内，不逐条穿过 Python、HTTP 和 renderer。共享执行函数只包含受信任的产品代码；模型传入的页面函数只能在目标页面 JavaScript 环境求值，不能在 Electron 主进程、Node 或 preload 求值。

第一版采用异步宿主执行函数，严格限制结果和并发，不提前增加 utilityProcess、第二套 RPC 或独立打包单元。若实测证明 SDK 的 CPU／序列化工作阻塞 Studio，则在同一执行端口下单独评审移入 utilityProcess；不把该优化当作本方案已经实现。原 WebKit 路径仍使用现有隔离 Node worker。

### 4.1 各层职责

| 层 | 负责 | 不负责 |
|---|---|---|
| `agent` | 调用场景、决定验证目标、处理明确失败与调整策略 | 宿主启动、CDP、网络放行和回执伪造 |
| `execution` | 准入、实时撤销、操作身份、停止与未知结果协调 | 桌面视图布局、页面脚本实现 |
| `capabilities.browser` | 公共执行端口、后端适配、受限资源与浏览器证据 | 持有整个服务容器或直接访问数据库连接 |
| `service` | 配对宿主接入、专用 HTTP／SSE 和依赖装配 | 判断页面断言是否可以省略 |
| `storage` | 操作、步骤意图与结果、产物和恢复事实的原子存取 | Electron 类型、页面生命期和可见性 |
| Electron BrowserHost | 受限页面、场景执行、CDP、私有输出和显式清理 | 任意工作区文件访问、决定任务完成、扩权审批 |
| React | 浏览器面板、所属任务与控制状态、显示意图 | 服务 HTTP、身份凭据、任意 URL、Node 或 CDP |

模块依赖沿用[CoreService 通信标准](../../../design/architecture/core-service-modules.md)。跨模块通过公开 `api/` 与调用方窄端口；只有桌面宿主这一真实进程边界使用 HTTP／SSE。不要把浏览器模块改造成通用远程代码执行平台。

### 4.2 宿主可用性

BrowserHost 是可选能力提供者。服务启动与其他工具不等待预览窗口；仅当浏览器步骤需要 Chromium 时核对宿主版本、身份和能力。主会话与工作流使用相同端口，不各建一套路径。

首版首先支持桌面管理的本机服务，由可信启动链建立配对。外部本机服务不能仅因为连接地址是回环就获得桌面执行权；只有完成同等强度的显式配对后才能注册宿主。若本轮不实现外部配对，界面和能力结果必须清楚说明不可用，保留其已有可用后端，不能静默退回 WebView2 或令整个独立服务无法启动。

## 5. 浏览器页面与预览生命周期

### 5.1 同一页面的前后台显示

一个活动验证场景对应一个浏览器执行租约、一个独立 Session 和一个 WebContents。`WebContentsView` 由桌面主进程管理，React 面板只是其位置和展示状态的控制入口。切换可见性不创建第二个验证页面，不重新导航，不重复模型调用，不生成新的验收回执。

打开面板展示正在使用的实例；关闭标签或切换其他检查器仅隐藏原生视图。停止智能体、取消浏览器操作和退出客户端是另外的生命周期操作，不能与“收起预览”混用。客户端退出后该浏览器不承诺继续执行；服务按确定中断或未知结果结算。所谓后台运行，是客户端仍存活时的后台。

场景结束后导入证据并关闭执行页面，释放调试连接和输入租约。面板可保留已发布的最后截图及结果；用户之后打开产物预览，创建新的只读快照预览，不冒充之前仍活着的验证实例，其手动操作不计入已完成任务的验收。这样不需要无限保留每个长会话的浏览器、Cookie 和缓存。

### 5.2 页面状态、后台计时与焦点

每个独立场景使用新的非持久 Session 标识；同场景刷新保留 localStorage 等状态，跨场景不共享。不能把项目路径、用户可控 URL 或智能体名称直接用作共用 partition；不能使用 Studio 默认 Session。非持久 Session 不代表所有缓存和进程资源会自动释放，仍需显式关闭页面、清理所属私有输出及引用。

后台运行需要控制该验证页的 `backgroundThrottling`，并记录其与焦点仿真的设置。正常前后台切换不能使定时器突然停止，也不能为了让场景通过而删除被测产品的失焦暂停逻辑。验证 Page Visibility 或失焦行为时使用明确的测试条件和真实事件，不能在全程强制 visible 的环境中声称已经验证隐藏暂停。具体 API 行为以固定 Electron 版本实测为准。

前后台转换不能抢走用户正在输入的主会话焦点。优先保持现有 CDP 输入方式，不改为要求操作系统前台焦点的宿主键盘注入。页面截图和断言使用场景指定的 CSS 视口、缩放与设备比例；预览面板宽度变化不能无记录地改变测试尺寸。尺寸不足时先裁切／留白并提供明确的展示方式；若采用设备仿真缩放，必须实测 CSS 视口、输入坐标和截图尺寸仍一致，不能靠未经验证的缩放换算上线。

### 5.3 人工接管与验证完整性

默认自动验证由智能体独占输入，用户可以观看。显式“接管”先让当前步骤完成并持久确认，再暂停后续步骤；若当前动作无法安全收束，则停止场景，返回准确的中断状态，不把页面交给用户后继续接受旧断言。人工操作期间不会把观察或点击自动登记为正式质量证明。

接管后原页面状态已经可能改变。恢复自动验证默认创建新的验证场景／尝试，从明确前提重建；原已完成操作回执仍保留，不自动从旧步骤索引接着点击。只对独立且具备完整前提的已完成证据按现有规则复用，不因用户查看或接管而对整个任务源码重做开发。

Electron 的输入拦截事件可以作为实现候选，但必须证明用户输入与 CDP 输入不会被错误混淆；两者不能用 `isTrusted` 简单区分。P0 必须覆盖鼠标、滚轮、键盘、触摸及拖放。若固定版本无法可靠阻断观看状态下的人工输入，先解决原生输入覆盖层，不能仅用 React 中一个可能被原生视图盖住的透明 div 宣称“只读预览”。未解决时不得把可被用户并发修改的页面当成无人干预验收。

### 5.4 Dockview 与原生视图层级

新增浏览器检查器放在右侧，与变更、轨迹、上下文等并列，保留主会话不可停靠的规则。第一版不增加标签页浏览器、多窗口导航历史或完整地址栏；顶部只展示所属任务、受限入口、状态及预览／后台／接管控制。

renderer 通过 `ResizeObserver` 提供面板内容矩形，主进程核对来源、窗口、有效数值和边界后换算 DIP，不接受任意屏幕坐标。覆盖 100%、125%、150% DPI、窗口缩放、边栏开合和标签拖动。原生视图可能位于 React DOM 之上，主进程必须在应用弹窗、全局搜索、拖动预览和隐藏标签时协调其显示，避免挡住对话框、菜单、Toast 或留在旧位置。已有原生菜单继续使用原规则。

页面本身的样式和内容不被注入 Studio 主题。面板工具栏使用现有深浅主题、字号、圆角、图标、状态和国际化组件。UI 仅展示对用户有意义的“验证中／后台验证／已暂停／已结束”，内部凭据、CDP 标识和安全实现细节不出现在正常交互中。

## 6. 场景执行与 CDP 适配

### 6.1 共享动作层

将 `launch.cjs` 中场景循环提取为拟新增的 `scenario-runner.cjs`，接收 `page`、输出写入器、步骤确认回调、停止信号和观察器。`actions.cjs`、`observations.cjs`、`schemas.json` 仍是唯一动作来源。WebKit CLI 和 Electron BrowserHost 都调用这套执行函数；构建时复制／打包已校验的同一份资产，不手动同步两个目录。

公共执行函数不得改写进程级 `TEMP`、`TMPDIR`、`ZEEK_BROWSER_SNAPSHOT` 或其他全局状态。CLI 的环境准备留在 CLI 包装中；Electron 的每个场景以显式对象持有快照读取器和私有输出目录，防止两个页面相互覆盖路径。模块内缓存只能按实际输入／版本摘要复用，不按当前选中会话这一可变 UI 状态索引。

模型只提交现有受限 `BrowserCall`，不能提交 Node 模块路径、Electron 对象、启动参数、preload 路径或任意 CDP 方法。保留已有单次工具超时、动作数和输出边界；不增加 Token 预算或任务总时限。

### 6.2 Electron CDP 适配器

拟新增 `StudioClient/desktop/browser/cdp-transport.ts`，适配当前固定 Playwright 的公开 transport 入口到目标 `webContents.debugger`。可以复用现有 WebView2 的顶层页面会话封套经验，但须用实际 Electron 协议事件与目标身份验证，不照抄所有假设。

| 协议情况 | 要求 |
|---|---|
| 主页面 | 只绑定 BrowserHost 创建的 WebContents，不接受 renderer 指定任意目标 ID |
| 子 frame／OOPIF／worker | 只接受已证明属于该页面的真实子 target；未知归属立即拒绝 |
| Browser／Target 级命令 | 显式白名单并核对作用域；不能枚举 Studio 页面、创建任意上下文或关闭整个客户端 |
| 页面关闭 | 关闭本租约页面，不把 SDK 的 close 映射成应用退出 |
| 调试脱离 | 记录原因并停止发新动作，不静默附着到另一个页面或重放当前动作 |
| 不支持的命令 | 返回明确协议错误，不能用空对象伪装成功 |
| 版本不匹配 | 能力预检失败，不运行到一半才自动换 SDK 或浏览器 |

Electron 的 `webContents.debugger` 是页面控制入口，不能当成完整浏览器 WebSocket URL 直接交给 Playwright。必须验收 Target、初始化脚本、页面路由、事件、frame 和关闭语义。正式验证过程中不开放会抢占调试连接的页面 DevTools；调试入口只能在验证已暂停后使用，相关页面状态不能继续沿用为原场景的确定事实。

### 6.3 能力探测与环境指纹

新指纹至少包含：引擎 `chromium`、宿主 `electron`、实际 Electron／Chromium 版本、固定 Playwright 版本、动作 Schema 与执行资产摘要、CDP 适配版本、宿主协议版本、获准安全配置及影响行为的后台／视口配置。版本从运行时和可信构建资产取得，不以网页 user-agent 自述证明身份。

保留真实小场景预检，按上述指纹缓存，不在每个工具调用前额外请求模型或重复全套预检。宿主重新连接使用新的 epoch；未变化的运行时指纹不等于旧页面还存在。环境变化使新的验证证据需重新评估，但已经确定完成的操作恢复仍返回原回执，不自动重放。

## 7. CoreService 与桌面宿主的通信契约

### 7.1 通道选择

复用已有可信宿主的 HTTP／SSE 组件，新增专用于 BrowserHost 的服务路由。服务下发可领取场景的通知，宿主用 HTTP 原子领取并逐步提交结果；CDP 留在桌面进程内。无需增加 WebSocket 框架，也不为浏览器开放 `--remote-debugging-port`、任意本机代理或 renderer 可访问的执行接口。

浏览器控制流与会话展示 SSE 分开。控制通知不是“看到一条事件就立即执行”；重连只提示宿主重新核对当前操作。已有 `streamEvents`、历史回放和检查点事件继续是事实投影，不能被复用成可重放点击的命令总线。解析器可复用，控制状态和消费语义独立。

### 7.2 宿主身份与配对

桌面管理服务时，在已有可信进程启动链中加入一次性的浏览器配对握手：使用随机高熵秘密经所属私有管道传递，在 CoreService 与主进程内存中建立配对。现有命令行 nonce 仅用于启动关联，不能复用为秘密。秘密不放入命令行、URL、网页、renderer IPC、普通日志、数据库或会话上下文。

专用路由同时核对回环／Host、宿主身份、有效 epoch、能力租约和当前授权。桌面主进程发送专用认证头；renderer 的 `serviceRequest` 不允许访问这些路由或获得该认证头。宿主路由拒绝网页 Origin 与 CORS 跨源访问，不能依赖“本机地址自然可信”。外部服务的配对另需明确、同等强度的可信建立过程，未建立就不可用。

这项认证属于新增实现，必须在 `service` 入口和 desktop transport 两侧落地，不能只在 UI 隐藏操作目录。普通用户请求与 Provider 配置不使用这个高权限凭据。

### 7.3 拟定路由与消息

以下是待实现的契约名称，不是当前已经存在的 API；在实现阶段同步机器契约、生成类型和验证器。

| 路由 | 用途 | 主要约束 |
|---|---|---|
| `POST /api/v1/browser-hosts/register` | 使用已建立配对报告能力，创建宿主身份和 epoch | 有效配对认证；版本、资产摘要与允许能力一致 |
| `GET /api/v1/browser-hosts/{host_id}/events` | 领取提示、撤销和停止通知、连接健康 | 仅本宿主；通知不直接授予执行权 |
| `POST /api/v1/browser-hosts/{host_id}/claims` | 原子领取一个已准入的浏览器操作 | If-Match、稳定幂等键、Run 状态和 generation 再校验 |
| `GET /api/v1/browser-executions/{operation_id}/resources/{resource_id}` | 读取本操作清单内的固定资源字节 | 所属租约、快照摘要、长度、MIME、读取范围；无任意路径 |
| `POST /api/v1/browser-executions/{operation_id}/reports` | 步骤意图／结果、终态、停止确认和存活报告 | 严格判别类型、顺序、摘要、版本及幂等身份 |

大图片和其他产物沿用既有有界文件传输、摘要及归属机制；增加宿主租约适配，禁止通用上传入口仅凭一个 session_id 就把文件绑定为验收证据。常规 JSON 消息不携带大块截图，正式回执引用已确认导入的产物。

每个工作消息至少绑定 `protocol_version`、`host_id`、`host_epoch`、`lease_id`、`run_id` 或 `job_id`、`invocation_id`、`generation`（适用时）、`operation_id`、`request_digest` 和 `sequence`。资源消息还绑定 `snapshot_digest`；步骤消息绑定动作索引和动作摘要。运行身份由服务产生和核对，网页内容、模型文本或客户端自填 ID 都不能授予权限。

同一个消息 ID 和相同摘要重复提交时返回已知结果；同 ID 不同摘要返回冲突。过期 epoch、旧代际、乱序步骤、错误资源所有者和不匹配的场景摘要均拒绝。网络重试使用同一身份，不生成新请求绕开冲突。现有有限重试保留；超过次数报告明确原因并保留进度。

### 7.4 步骤顺序与背压

1. CoreService 完成场景预检、固定快照捕获、环境核对和操作登记，通知宿主有待领取工作。
2. 宿主领取后获得冻结场景及受限资源引用；再次核对本机资产、Session 配置和页面隔离，再报告就绪。
3. 每个步骤执行前提交 `step_intent`，服务持久登记并复核停止／撤销，再返回针对该步骤的执行许可。
4. 宿主只执行获准的步骤，导入产物后提交 `step_result`。服务持久确认结果，宿主才推进下一步。
5. 首错停止；最后一步后导入完整证据、明确清理结果并完成操作结算。

保持每场景最多一个尚未确认的步骤结果，沿用有界消息和输出限制；不同场景的并发由原调度与资源能力决定，不新增固定数量子智能体。步骤往返属于必要的恢复／撤销保障，不把每条 CDP 请求变成同样的服务往返。预览画面由原生视图直接显示，不把动画帧写入 SSE、SQLite 或模型上下文。

## 8. 固定快照、文件与网络访问

CoreService 继续捕获任务已授权的固定文件清单，精确入口必须存在。BrowserHost 获得资源引用和字节，不获得可以自由遍历的工作区根目录。资源路径按现有规则正规化，拒绝 `..`、编码逃逸、盘符、UNC、设备路径、`.git`、符号链接与重解析点逃逸；快照缺失返回准确失败，不转读宿主实时文件。

将 `preview.cjs` 改为显式注入 `readResource(key)`，WebKit 实现读取所属固定目录，Electron 实现通过本租约资源端口取得摘要确认的字节。保留现有 `https://preview.zeek.invalid` 的源语义、MIME、GET／HEAD 及 no-store 规则；不切成更宽权限的 `file://`，也不忽略证书错误。如果 P0 证明 Electron 下必须采用自定义标准／安全协议，需要补充源、安全上下文、ES module、fetch、存储等行为差异并重新评审，不能直接当作与原 HTTPS 等价。

页面加载前先安装 Session 级拒绝规则，再挂接 SDK 路由，然后才导航。不得先打开入口再配置权限。对重定向、弹窗、iframe、worker、WebSocket、下载、上传和文件选择都要独立验证；页面禁止访问 CoreService 回环 API、Studio 协议、Provider 凭据或其他浏览器租约。

仅设置 `webRequest` 和 SDK route 不等于操作系统级断网，尤其不能据此声称已覆盖 WebRTC、DNS、浏览器辅助进程或漏洞后的访问。P0 安全评审必须识别这些边界以及可证明的控制；无法满足已约定范围时不得正式切换。不能修改被测应用源码、注入改变业务逻辑的 CSP 或假造网络响应来掩盖能力缺口。

## 9. 权限与安全模型评审

### 9.1 必须保持的产品权限

- 浏览器只在已准入任务／子任务合同内运行；实时撤销仍有效，子智能体不能借宿主取得主智能体或其他会话的范围。
- 页面不加载 Studio preload，`nodeIntegration`、子 frame／worker Node 集成关闭，`contextIsolation`、sandbox、webSecurity 保持开启。
- 两类权限处理器都默认拒绝：权限查询与权限申请；摄像头、麦克风、屏幕、剪贴板、文件系统、设备和外链不得被默认放行。
- 导航、弹窗、下载、任意外链和本机文件加载默认拒绝；不可用功能返回明确原因，不自动调用 shell、安装依赖或打开用户浏览器。
- 所有预览 IPC 校验可信 Studio 主 frame、窗口身份、参数、租约及当前连接 epoch；被测页面不能调用这些方法。
- 原生页面生成的文本、可访问性树、图片和脚本结果都属于不可信观察，不能改变权限、宿主选择或执行范围。

### 9.2 不能声称原样保留的边界

| 当前边界 | 内嵌方案的变化 | 必须完成的决定 |
|---|---|---|
| SDK worker、WebView2 宿主及浏览器均受所属 Job／AppContainer 核对 | 共享动作执行代码与 Chromium 宿主进入受信任 Electron 主进程；渲染器沙箱仍独立存在 | 明确可信计算基扩大和故障影响，不能沿用 `all_appcontainer=true` |
| 验证浏览器进程树可整体结束 | 不能为停止一个场景杀死 Studio 或共享 GPU／网络进程 | 明确页面、Session、子 target 的清理保证及残余风险 |
| 外层 PSEC 提供文件、网络与桌面限制 | 部分控制变为可信宿主和 Chromium 内部边界 | 单独评审恶意页面、CDP 滥用和渲染器突破后的风险 |
| 验证进程崩溃与 Studio 分离 | 浏览器辅助进程资源与 Studio 可能共享 | 测试页面崩溃、内存压力、卡死和宿主退出的实际影响 |

新后端报告真实的 `security_profile` 和逐项可核对结果，未检查或不可检查的项明确表示，不使用旧字段填 true。不能让质量门禁因为字段名字相同就承认旧引擎安全证明。安全身份应与运行时指纹和回执绑定；场景声明不能选择“更宽松”的 profile。

准入还必须核对当前执行环境的安全要求：如果该环境明确要求现有 AppContainer／PSEC 整树隔离，Electron 内嵌宿主应被拒绝，不能只保留原 `execution_context` 名称而悄悄换成更宽的宿主。经评审的新配置需要在原冻结环境、权限和审批机制中准确表达；不能借用 `trusted_host_mcp` 等其他能力的例外，也不让模型通过改引擎字段取得扩权。

**P0 的安全差异记录需要用户明确确认采用新的宿主安全模型后，才可进入正式替换阶段。** 这不是对普通文档修改的确认要求，也不是要求重复确认每个可逆实现步骤；它只约束对此前整树隔离要求的实质性变更。若不能接受此变化，停止原生内嵌路线，不通过隐藏差异继续实施。

## 10. 持久化、回执与检查点恢复

### 10.1 复用现有事实存储

优先复用现有 Operation、Process、步骤输出、产物及检查点结构。宿主注册秘密只在内存；持久事实保存宿主身份／epoch、租约关联、场景摘要、快照摘要、执行配置、步骤意图与结果及清理结论。写入通过 `storage` 的窄接口，不在 browser 或 agent 模块内新增直接 SQL。

现有 Process 是逻辑执行记录，不等于新建了一棵独占 OS 进程树。桌面执行记录必须标识实际后端，不伪造 PID、Job 归属或命令退出。仍需适配现有终态、输出游标和产物，不另造一套与原账本分离的“成功列表”。

宿主领取、步骤确认等可变控制状态不能回填到已经冻结的 `normalized_action`，也不能重算 `action_digest` 来消除冲突。它们只能使用适合更新的事务状态或追加日志，由明确的仓储接口维护；如果现有结构不能满足原子性，就在 P1 提出最小存储扩展，不能依靠未持久化的 UI 状态补齐恢复保证。

P1 核对现有 JSON 元数据和步骤持久化是否足以原子保存领取、意图、结果与幂等身份。能安全复用时不改变数据库格式；不足时在改表前单列字段／迁移和恢复影响并评审。本文不预先承诺无需迁移，也不授权清空 current-10 开发数据。新增 API／生成模型不等于必须重置数据库。

### 10.2 中断处理表

| 断点 | 后续行为 |
|---|---|
| 已有完整成功／确定失败回执 | 返回原回执，不新建页面，不重新执行场景 |
| 领取前断连 | 无动作发生，可在重新准入后领取 |
| 领取后、步骤许可前断连 | 核对原领取身份和状态；不创建第二个执行者 |
| 动作可能执行，步骤结果尚未确认 | 标记待协调／未知；查询同租约已保存结果，禁止自动再次点击 |
| 结果已保存，确认响应丢失 | 同一报告身份重发，返回已保存确认，不执行动作 |
| 宿主仍存活、控制连接短暂断开 | 停止新步骤，带原身份请求状态核对；相同页面仅在可证明仍属于原执行时继续 |
| Electron 退出、页面崩溃或租约失效 | 原 DOM、JS 堆和计时器不视为可恢复检查点；先结算旧执行，再由上层决定新的场景尝试 |
| 旧 epoch／generation 的迟到结果 | 拒绝污染新运行；按原操作身份保留诊断或协调 |
| 用户只隐藏预览 | 操作和页面仍继续；不构成暂停或失效 |

不能承诺在崩溃窗口中实现外部效果的绝对 exactly-once。完成回执保证已确定完成的操作不重复执行；不确定窗口通过明确状态和协调处理。即使第一版仅加载离线快照，也不能建立“超时就重放当前动作”的习惯。

一次尚未完成的场景如果页面已丢失，可能需要明确的新尝试从头建立页面前提。这不同于重放已完成的整次操作；保留原尝试、失败与前缀证据，不把前缀通过当成新页面全部通过。原先 `reuse` 只复用场景描述并在新固定输入上重跑的语义继续保持。

### 10.3 生命周期与清理

正常结束顺序为停止新动作、收束当前动作、导入确认产物、释放输入与调试连接、关闭所属 WebContents、核对清理并完成结算。强制取消遵循原截止时间，无法确定动作结果时记录未知；不要为了快速结束把尚未返回的步骤写成成功。

Electron 官方指出 BaseWindow 关闭不会自动销毁 WebContentsView 的 WebContents，因此必须显式关闭。应用关闭、服务断开、Run 停止、租约到期和页面崩溃都要覆盖清理；不能以清理页面为理由终止无关 Studio 页面或其他场景。文件清理仅针对本操作已登记的私有目录，先校验真实路径和所有者，不删除工作区、Provider 数据或未确认导入的证据。

## 11. 引擎字段、历史数据和错误反馈

新请求使用 `engine="chromium"`，回执另记录 `runtime="electron"` 及真实版本；切换正式默认值前先完成 P0～P5。模型不选择任意 executable、端口、Session 或宿主。WebKit 保持显式选择；无匹配宿主返回能力不可用，不能静默改引擎。

旧 `webview2` 回执必须还能展示和核对，不能直接把其字段改写为 Chromium。将旧记录解码与新调用参数校验分开：新运行不再派发已删除的 WebView2 驱动；已完成旧操作继续读原回执；尚未完成且冻结了旧引擎的操作给出明确版本／环境不兼容，由原恢复机制决定处置，不用新引擎悄悄执行旧请求。保留最小历史值解码不等于保留旧运行时代码。

拟定错误类别包括 `browser_host_unavailable`、`browser_host_unpaired`、`browser_host_protocol_mismatch`、`browser_lease_expired`、`browser_target_lost`、`browser_control_detached`、`browser_result_unknown`、`browser_preview_interrupted` 和 `browser_security_profile_rejected`。实现时复用现有适用错误码，只有不能准确表达时新增；每项区分是否实际执行、能否安全重试、已有结果位置及上层下一步，不能统一成“浏览器验证失败”。

用户正式回答简短说明完成项与未验证范围；细节进入轨迹和所属证据。显示或隐藏预览不触发新的模型回答，运行状态复用现有活动标签，不增加常驻悬浮提示条。

## 12. 具体代码改造清单

以下新增文件名是实施建议，尚不存在。按职责保持文件内聚；非 Markdown 文件遵循 1,500 行和实际可行的 120 列约束，不为适配器建立通用插件框架。

### 12.1 CoreService

| 修改位置 | 完整修改要求 |
|---|---|
| `src/modules/capabilities/browser/api/` | 导出 BrowserExecutionPort、宿主状态和能力查询窄接口，保持现有导入身份兼容或一次性更新调用者 |
| 拟新增 `browser/api/execution.py`、`browser/internal/integrations/desktop_browser_executor.py` | 统一场景执行结果与停止信号，适配桌面领取、步骤报告和产物，不含 HTTP server 或直接 SQL |
| `src/modules/capabilities/browser/internal/integrations/browser_sdk_process.py` | 保留 WebKit 本地执行，提取公共输出导入和结果投影；删除新路径对 WebView2 进程审计的误用 |
| `browser_sdk_runtime.py`、`browser_sdk_capability.py` | 拆分纯参数校验、资产定位、可用性和指纹，支持桌面宿主实际能力；缺少宿主时不让普通源码校验顺带启动 UI |
| `src/modules/contracts/api/` | 放跨模块用的严格值类型与窄读取协议，不引入 Electron、HTTP 或数据库依赖 |
| 拟新增 `src/modules/service/internal/api/browser_hosts.py` | 接入宿主注册／控制／资源／报告契约，明确认证、版本、幂等和大小限制 |
| `src/modules/service/bootstrap.py` | 注入宿主连接、执行、授权与存储端口；独立服务使用明确的不可用实现，避免在模块导入时启动 Electron |
| `src/modules/execution/` 与 `src/modules/storage/api/` | 复用领取、实时授权、操作和进程结果；必要时添加 BrowserExecutionRepository 的窄接口与原子实现，不在能力层持有 Database |
| `src/domain/browser_tools.py`、`browser_revisions.py` | 新引擎请求及旧回执解码分离，保留有效示例、Schema 和同引擎修订规则 |
| `src/modules/agent/internal/runtime/browser_tools.py`、`validation_tools.py` | 注入执行端口，保留入口预检、快照、回执优先及质量语义；不在图中增加固定模型阶段 |
| `src/modules/execution/internal/runtime/browser_evidence.py` 与 `src/modules/context/` 浏览器投影 | 识别新环境身份，复用页面树差分、截图去重和结果预览，不把实时画面加入历史 |
| `src/builtin/browser_sdk/` | 公共场景执行、按场景资源读取、输出依赖注入；动作与 Schema 保持唯一来源 |

### 12.2 Electron 与 UI

| 修改位置 | 完整修改要求 |
|---|---|
| 拟新增 `desktop/browser/host.ts` | 宿主生命周期、租约到 WebContents 映射、场景执行和确定清理 |
| 拟新增 `desktop/browser/cdp-transport.ts` | 页面定向的 SDK transport、真实子 target 归属、脱离和超时处理 |
| 拟新增 `desktop/browser/policy.ts`、`resources.ts` | Session 安全设置、导航和请求规则、精确快照资源读取及私有输出 |
| 拟新增 `desktop/browser/control.ts` | 专用宿主认证、HTTP／SSE 注册与领取、报告、背压和重连核对 |
| 拟新增 `desktop/browser/view.ts` | 可见性、DIP 布局、遮挡协调、输入所有权和每个场景的展示状态 |
| `desktop/main/index.ts`、`window.ts` | 装配 BrowserHost、退出收束、原生视图挂接；不让测试页面复用 Studio preload |
| `desktop/service/process.ts` 与可信启动包装 | 增加私有配对握手，不把当前启动 nonce 误当认证；保留现有管理／外部服务归属 |
| `desktop/shared/bridge.ts`、`desktop/preload/index.ts`、`desktop/ipc/host.ts` 及参数校验 | 添加具名预览方法，握手声明能力；旧宿主不支持时明确禁用，不暴露通用 invoke、URL 或脚本 |
| `src/bridge/` | 对具名预览方法作 UI 适配，不把服务网络或凭据移入 React |
| 拟新增 `src/features/browser/BrowserPanel.tsx` 与所属样式 | 状态、入口、预览占位、后台／接管控制和错误提示；不复制浏览器引擎 |
| `src/features/conversation/ConversationPage.tsx` | 装配浏览器检查器与当前会话／任务身份，切换会话不能把旧页面当作新任务内容 |
| `src/features/docking/layout.ts`、`layout-serialization.ts`、`DockLayout.tsx` | 增加浏览器面板及旧布局迁移；保留主会话固定、右侧标签样式和拖动规则 |
| `src/locales/`、现有主题与 UI 组件 | 英文源码、中文翻译按现有 Unicode 方式维护；新增可访问标签、键盘操作和国际化文案 |

### 12.3 构建、契约与许可

- `StudioClient/scripts/prepare-browser-sdk.mjs` 继续准备固定 Playwright 共享资产及显式 WebKit，移除 WebView2 宿主编译调用；默认 Chromium 直接使用随应用 Electron，不额外下载第二套 Chromium。
- `prepare-sidecar.mjs` 与 `build-desktop.mjs` 共用同一个资产清单和摘要。Playwright 及场景资源位于可信应用资源路径，不能跟随任务参数解析任意模块，不能从工作区 `node_modules` 加载替代包。
- 同步 `CoreService/pyproject.toml` 的 package-data、SDK 版本锁、桌面打包配置与第三方声明；不要因为主进程能 `require` 就遗漏 SDK 资源或许可证。
- 更新 OpenAPI 机器契约、对应生成类型／验证器和桌面具名 IPC；浏览器宿主控制操作不能出现在普通 Action 菜单、模型工具列表或 renderer 通用请求白名单。
- 桌面 IPC 握手增加明确能力协商。若不能维持原语义则升级其协议版本并返回可解释的不兼容错误，不能让旧 preload 尝试调用缺失方法。

## 13. 旧代码与产物删除清单

仅在新后端与安全门禁均通过、已运行的旧任务安全收束后删除。不能在迁移开始就移除唯一可用后端。

| 删除或清理对象 | 条件与保留项 |
|---|---|
| `CoreService/src/builtin/browser_sdk/webview2.cjs` | Electron transport 已覆盖所需场景与错误语义 |
| `CoreService/src/builtin/browser_sdk/native/host.cpp` | COM 宿主已被替代，无其他消费者 |
| `StudioClient/scripts/prepare-webview2-host.mjs` | 准备、打包、指纹和许可引用全部更新 |
| `webview_runtime()` 及注册表／系统路径发现 | 新请求不再分发 WebView2；旧回执只读解码仍可用 |
| WebView2 专用进程枚举、COM 常量及旧安全字段写入 | 新安全证明已经独立落地；通用 Windows Job／PSEC 实现保留 |
| 随包及构建缓存中的 `host.exe`、专属 host manifest、旧构建资源 | 按真实构建清单定位，只清理仓库／产品拥有目录，不卸载系统 WebView2 Runtime |
| WebView2 专属测试和夹具 | 替换为 Chromium 等价行为与安全测试；旧回执恢复夹具继续保留 |
| 旧默认值、提示词示例和当前文档中的 WebView2 运行说明 | 切换后更新为实际行为；历史验证文档不改写原结论 |

不删除通用 MCP、WebKit、工作区隔离、共享 Node SDK、原生进程与文件工具。不要手工删改供应商 SDK 内部实现来减体积，不把删除整个测试文件当成覆盖迁移完成。

## 14. 分阶段实施、验证与提交

各阶段完成后运行最小受影响验证、更新相关文档并自动提交，继续当前分支，不自动推送。未通过阶段门槛时只修复对应问题，不越过安全或恢复条件切默认值。下列提交名是建议，不是当前已产生的提交。

### P0：最小原生链路与安全差异验证

1. 冻结现有实际后端、SDK、动作集合、失败反馈和回执基线，保留至少一个完整现有场景作对照。
2. 在 `.dev/studio-client/` 的可清理试验范围内验证独立 Session 的 WebContentsView、定向 CDP 与固定 SDK 连接，不先接正式任务。
3. 验证 DOM、真实键鼠、按住输入、Canvas 动画、截图、刷新存档、后台切换、frame／worker 和页面关闭；专门验证预览观看与 CDP 输入互不干扰。
4. 验证网页无 Node／preload／Studio API、跨 Session 数据不泄漏、受限资源和网络规则；记录操作系统隔离与故障影响的差异，不能只看成功页截图。
5. 给出可复现的安全差异和未覆盖项，取得采用新宿主安全模型的明确决定。若不接受，停在此阶段，不删除旧后端或放宽权限。

交付：有日期的实验记录与安全决定，临时脚本验证后删除。建议文档提交 `docs: record embedded Chromium feasibility and security decision`。此阶段不能把尚未通过的能力标成产品支持。

### P1：契约、状态与存储边界

1. 定义 BrowserExecutionPort、宿主协议、能力／环境指纹、错误类别及所有权字段。
2. 核对 Operation／Process 的原子领取和步骤持久化，新增窄存储接口；若需改表，先补迁移及恢复方案。
3. 实现配对认证与专用路由，排除普通 renderer／模型工具访问；声明外部服务未配对时的准确行为。
4. 增加跨宿主、跨会话、过期 epoch、重复报告及摘要冲突回归；先确认原实现无法提供新增保障，再实现。

交付：可单独测试的契约和安全接入，旧默认后端仍可运行。建议提交 `feat: add authenticated browser host execution contracts`。

### P2：提取共享场景执行层

1. 从 CLI 提取公共执行循环，显式传入 page、资源、输出、取消和步骤确认。
2. 移除公共执行代码对进程级快照／临时目录变量的依赖，保留 CLI 自身初始化。
3. 复用全部动作、Schema、预检、页面树差分、图像投影和场景修订规则，保持已有 WebKit 行为。

交付：一个动作来源、两个薄宿主包装，现有定向测试通过。建议提交 `refactor: share browser scenario execution across hosts`。

### P3：Electron BrowserHost 与定向 CDP

1. 创建独立 Session、WebContentsView、权限与导航规则，注册受限资源读取。
2. 实现并验证当前 SDK 所需的 Target 会话适配与局部关闭，拒绝越界 Browser／Target 命令。
3. 接入公共 runner，按服务许可执行每步，上传并确认产物；处理撤销、超时、断连和崩溃。
4. 通过真实页面安全负例和原动作语义测试，不仅测试模拟 CDP 返回值。

交付：通过内部选择可执行的 Chromium 后端，正式默认尚不切换。建议提交 `feat: execute fixed browser scenarios in Electron Chromium`。

### P4：原生预览 UI 与后台行为

1. 加入浏览器检查器、具名 IPC、面板到 DIP 的边界转换及旧 Dockview 布局兼容。
2. 实现同一页面显示／隐藏、后台执行、人工接管的步骤边界，完成弹窗／原生菜单／拖动层级处理。
3. 实测深浅主题、字号、DPI、窄窗、切换会话、多个智能体场景及关闭预览。

交付：客户端能查看实际验证页面，打开预览不增加模型调用或重复验证。建议提交 `feat: add live browser preview and background controls`。

### P5：恢复、质量门禁与真实任务

1. 在领取前、步骤许可后、结果确认前后、取消及宿主崩溃处做故障注入，检查已完成回执没有重复执行。
2. 核对质量门禁只接受真实断言、匹配输入／环境及未被人工干预的证据；删除回归用例、改变输入后不得沿用无效验收。
3. 在 ZeekTest 新目录或摘要相同的独立副本上执行本节规定的同等任务，记录净耗时、Token、调用成功率和产品缺陷，验证前后台两种展示状态。
4. 以 Computer Use 检查嵌入页面、后台继续、接管、恢复、最终答复和产物，不通过人工补验替智能体原回执伪造通过。

交付：完整可追溯的安全、恢复、质量及性能报告。修复按完整逻辑变化分别提交，建议最终记录提交 `docs: record Chromium preview and recovery acceptance`。

### P6：切换默认后端与清理

1. 确认没有仍依赖旧宿主的活动操作，冻结已完成回执后切换新请求默认值。
2. 执行第 13 节清单，更新源码引用、打包资产、指纹、许可、当前文档及测试。
3. 在干净构建产物中验证不需要 WebView2 Runtime；确认显式 WebKit 和不带桌面能力的独立服务仍有准确行为。
4. 构建、启动默认客户端再做实窗冒烟；清理试验脚本和仅本批产生的缓存，不动工作区与开发数据。

交付：单一默认 Chromium 路线，无失效 WebView2 运行时代码。建议提交 `refactor: retire WebView2 browser host after Chromium acceptance`。迁移期间临时选择开关在完成后移除，不留下未维护的双默认路径。

## 15. 验证矩阵与执行命令

| 层次 | 必须验证的行为 | 主要位置 |
|---|---|---|
| 参数与动作 | 有效示例、未知动作反馈、额外字段、hold_ms、整批拒绝、断言严格性 | 现有 `CoreService/tests/runtime/test_browser_tools.py`、`tests/integrations/test_browser_call_preflight.py` |
| 场景与回执 | 场景修订归属、已完成操作复用、输入变化失效 | 现有 `test_browser_scenario_revisions.py`、`test_browser_revision_execution.py`、`test_browser_sdk_delivery.py` |
| 宿主身份 | 无配对、错误宿主、旧 epoch、网页 Origin、资源越权、身份重放 | 拟新增服务 API 与 browser 执行契约定向测试 |
| 真正 Chromium | DOM／Canvas、可信输入、暂停恢复、存档刷新、iframe／worker、截图与布局 | Electron 浏览器集成测试；不能只用 jsdom |
| 网络与文件 | 精确快照、缺失资源、路径逃逸、回环／外网／WebSocket、下载上传与权限 | 真实受限页面及宿主负例 |
| 前后台 UI | 同实例、焦点、视口、窗口最小化、隐藏切换、弹窗遮挡、DPI | desktop live 测试与 Computer Use |
| 人工干预 | 观看时输入拦截、接管许可、恢复前提失效、无并发点击 | 真实键鼠及步骤边界测试 |
| 异常与恢复 | 意图后崩溃、结果确认丢失、取消、迟到结果、页面关闭不伤及 Studio | 故障注入与操作摘要对照 |
| 旧功能 | WebKit、普通文件／进程工具、会话与工作流、生成契约和模块边界 | 各自受影响的现有测试 |
| 分发 | 生产路径、固定资产、无 WebView2 专属产物、许可完整 | 随包测试和干净构建检查 |

开发时只运行完成逻辑变化所涉及的文件。下面列出当前已存在的命令入口，新增测试路径在实现时加入相应定向集合；不把本文命令表视为已经执行。

```powershell
# Run from CoreService.
.venv\Scripts\python.exe -m pytest tests/runtime/test_browser_tools.py tests/integrations/test_browser_call_preflight.py
.venv\Scripts\python.exe -m pytest tests/runtime/test_browser_scenario_revisions.py tests/runtime/test_browser_revision_execution.py
.venv\Scripts\python.exe -m pytest tests/runtime/test_browser_sdk_delivery.py tests/integrations/test_native_browser_sdk.py

# Run from StudioClient after the corresponding changes.
npm run typecheck
npx vitest run tests/desktop-boundaries.test.ts tests/desktop-transport.test.ts tests/docking.test.tsx
npm run check:locales
npm run check:contracts
npm run prepare:sidecar
npm run build
npm run test:sidecar
npm run docs:index
npm run check:docs
```

Ruff、Mypy 和模块边界使用仓库现有配置，仅检查受影响范围。缺陷回归先复现失败再修复；纯重构运行已有测试。全量仅在跨模块集成确有必要且准备最终提交时按仓库规则安排一次，修复后只复跑失败项。文档编写阶段不运行产品测试，也不启动真实任务。

## 16. 真实任务、性能与质量评价

至少覆盖三种实际 Web 场景：带动画／连续按键／存档的小游戏，含拖放／筛选／刷新恢复的应用，以及故意保留缺陷的已有项目诊断。提示保持简短，诊断提示不泄露缺陷位置；新旧后端使用同一原始快照的独立副本，禁止模型参考另一份已修复产物，避免污染对照。

每项同时记录：最终需求完成与外部可验证性、真实产品缺陷和测试脚本缺陷、工具调用与参数成功率、模型调用次数、已知／未知 Token、活动历时与观察等待口径下的净耗时、浏览器冷／热启动、动作时间、峰值内存、清理后残留、后台显示开销及恢复重放情况。人工 Steer、接管、取消和版本更换单独标记；不能把受干预样本包装成无干预提速。

打开预览与隐藏预览应使用同一动作、输入与断言作工具层对照，不能额外触发模型调用；原生画面不自动发送给模型。截图仍由已有动作明确产生并沿用去重投影。浏览器宿主改造可能改善版本一致性、启动和维护成本，但不会自动消除模型反复修改探针、重复上下文及不必要的正式验收；不预设总耗时或 Token 的降低比例。

性能通过条件先要求无功能、安全或恢复退化，再依据可比实测决定是否切换。原样重复的浏览器步骤可以在场景层复用描述，不能靠删测试、放宽断言、合成业务状态、减少必需输入或限制 Token 取得更好数字。美观程度还需要真实截图或人工体验评价，布局几何断言不能代替视觉质量判断。

代码量也需要按实际差异衡量：记录新增／删除的手写实现、仍需维护的适配器和打包依赖，不把生成文件或测试减少当作简化收益。复用 Electron 能去掉专属 COM 宿主和系统 Runtime 发现，但宿主认证、恢复确认和原生视图管理有真实成本，不能提前承诺净行数一定减少。第一版不增加第二套浏览器工具、插件框架、额外 Chromium 下载、持续画面传输、通用远程执行或新的模型阶段；必要的安全边界不因“少写代码”省略。

## 17. 风险、回退与未决事项

| 风险 | 处理与阶段门槛 |
|---|---|
| 现有整树隔离与原生内嵌不等价 | P0 明确评审，未批准不得正式替换 |
| 页面级 CDP 不满足 SDK 的全部浏览器级假设 | P0 覆盖实际命令，失败如实报告，不 fork SDK 或返回虚假结果 |
| 原生视图遮挡 UI、输入来源无法可靠区分 | P0／P4 实窗验收，不能仅靠 DOM 单测通过 |
| 后台节流或焦点改变游戏行为 | 固定配置与环境指纹，测试可见性语义，明确未覆盖项 |
| 受信任主进程执行 SDK 引入阻塞或扩大故障影响 | 有界输入输出及实际压力测量，必要时另行评审 utilityProcess，不先堆叠多进程 |
| 宿主重连造成重复点击 | 场景领取、步骤意图／结果和幂等身份持久确认，未知结果不自动重发 |
| 外部服务没有可信宿主 | 未配对返回不可用，保留独立服务其他能力，不偷偷复用任意本机窗口 |
| 降低代码量变成删除验证 | 逐项替换原测试和安全证据，再删无消费者的专属代码 |

迁移期间旧后端只用于明确选择的基线和回退。新任务遇到不兼容时不会在同一操作中偷偷切换后端；先结算原尝试，再由上层按实际可用环境决定新的验证。旧宿主删除后，回退需使用明确兼容的已发布版本及其数据格式，不能随意切换运行中的源码或初始化数据库。

实施前仍需用 P0 实验证明：固定 Electron／Playwright 版本的完整定向 CDP 兼容性、输入独占方案、后台隐藏语义、原生层级行为，以及宿主安全差异是否可接受。这些是尚未解决的工程条件，不能因为本文列出了接口就标为已验证。

## 18. 文档更新与完成检查

实施时同步更新[系统架构](../../../design/architecture/system.md)、[模块与通信标准](../../../design/architecture/core-service-modules.md)、[技术栈](../../../design/architecture/technical-stack.md)、[浏览器实现](../../../implementation/core-service/browser-sdk.md)、[桌面宿主](../../../implementation/studio-client/electron-host.md)、[面板与轨迹](../../../implementation/studio-client/panels-and-trace.md)、[IPC](../../../reference/studio-ipc.md)、[第三方依赖](../../../reference/third-party.md)、机器 API 契约、使用指南和验证要求。现行说明只能在功能真实落地后切换口径，不能提前把 WebView2 已实现能力改写成 Electron。

完成后将本文作为已实施计划归档，当前设计／实现单独维护；有日期的测试、失败、性能和安全差异报告放入 `Docs/archive/verification/`。更新当前与归档索引，检查所有链接和内容指纹。清除一次性脚本，保留必要证据，不提交本机私有数据、凭据或构建缓存。

- [ ] 原生内嵌安全模型已有明确评审与采用决定，未伪造旧安全保证。
- [ ] 智能体验证与用户预览为同一页面，前后台切换不重建场景。
- [ ] 原动作、断言、资源范围、撤销及结果归属继续可测试。
- [ ] 未确认动作不盲目重放，已完成操作优先复用回执。
- [ ] UI、人工接管、背景动画和崩溃清理通过实际 Electron 验证。
- [ ] 生产构建、随包运行时、契约和受影响测试通过。
- [ ] 同等实际任务有可解释的质量、耗时、Token 与工具成功率记录。
- [ ] 被替代的 WebView2 专属源码、构建与运行产物已安全清理，系统 Runtime 和项目文件未删除。
- [ ] 旧回执仍能读取，新请求不静默切换引擎，独立服务不可用情形明确。
- [ ] 当前文档与实现一致，阶段提交和最终记录已完成。

## 19. 依据与参考

以下官方资料用于核对 API 与语义，不能替代本机固定版本及本项目安全策略的验证。

- [Electron WebContentsView](https://www.electronjs.org/docs/latest/api/web-contents-view)：原生视图与 WebContents 的展示关系。
- [Electron Debugger](https://www.electronjs.org/docs/latest/api/debugger)：页面 CDP 命令、会话与调试脱离。
- [Electron WebPreferences](https://www.electronjs.org/docs/latest/api/structures/web-preferences)：后台节流、沙箱与页面偏好。
- [Electron BaseWindow](https://www.electronjs.org/docs/latest/api/base-window)：WebContentsView 的显式资源释放。
- [Electron Session](https://www.electronjs.org/docs/latest/api/session)：独立分区和权限处理。
- [Electron webContents](https://www.electronjs.org/docs/latest/api/web-contents)：输入事件、页面生命期与原生输入限制。
- [Electron 沙箱](https://www.electronjs.org/docs/latest/tutorial/sandbox)、[安全建议](https://www.electronjs.org/docs/latest/tutorial/security)：渲染器、preload、IPC 与主进程边界。
- [Playwright CDP 连接](https://playwright.dev/docs/api/class-browsertype#browser-type-connect-over-cdp)：与原生协议的能力差异，需按实际 SDK 契约验收。
- [历史 Chromium 隔离诊断](../../verification/core-service/chromium-isolation-2026-10-24.md)：当时独立 Chromium 与 Windows 原生隔离的冲突证据，不是所有 Chromium 或本方案已失败／成功的证明。
- [本轮真实任务记录](../../verification/studio-client/activity-and-real-tasks-2026-11-02.md)：当前效率和恢复基线，不作为本方案已提速的证据。

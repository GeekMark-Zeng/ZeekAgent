---
status: current
reviewed: 2026-11-19
---

# Electron 桌面宿主的实现与边界

本页描述当前 Electron / TypeScript 实现。历史迁移证据另见[归档验收记录](../../archive/verification/studio-client/electron-migration-2026-10-25.md)，实现存在不代表全部交付门禁已经通过。旧 Tauri 文档仅用于追溯。

## 前后端分离

React 组件、CSS、字体、图标、会话状态投影与工作流编辑器继续原位复用。唯一桌面边界是 `window.zeekDesktop`：沙箱 preload 暴露具名方法，TypeScript 宿主执行 HTTP/SSE、原生对话框、文件传输、SDK 操作和窗口控制。renderer 不获得 Node、任意 IPC、磁盘写入或任意 URL 请求能力。

CoreService 仍负责智能体、动态子任务、权限、文件归属、隔离、质量门禁、凭据、数据库和检查点。桌面迁移本身没有清空开发数据；迁移后新增的[只读变更视图及通知](workspace-changes.md)通过公开 HTTP/SSE 提供。后续[浏览器改造](../core-service/browser-sdk.md)增加服务端的私有配对执行端口与薄路由，由 Electron 执行获准的固定场景；业务决策与持久状态仍在 CoreService，没有把工作流或质量裁决移入 UI。数据库保持 current-11。

```mermaid
flowchart LR
    UI[原 React 界面] --> Preload[沙箱 preload]
    Preload --> Host[TypeScript 桌面宿主]
    Host --> Protocol[HTTP SSE 与文件传输]
    Protocol --> Core[独立 Python CoreService]
    Host --> Supervisor[Python 监督器与 Windows Job]
    Supervisor --> Core
    Host --> Native[窗口 对话框 字体 日志]
```

## 代码归属

`desktop/transport/service.ts` 定义受信宿主内的 `ServiceTransport` 和工厂接口，统一普通请求、SSE、上传与下载；当前后端仍复用原 `CoreClient` 和异步解析，没有启动 utilityProcess。`DesktopHost` 只依赖这组高层方法，窗口／来源鉴权、请求通道准入、选文件授权、文档代次、ACK 和取消归属继续位于主进程。浏览器配对私有通道仍使用主进程持有的控制客户端。

后续可替换该工厂，将批量响应或 SSE 搬到 utilityProcess，而不用让 renderer 选择执行后端。替代实现必须保留原请求身份、不自动重发写操作、等待消费 ACK、取消与关闭释放、错误分类及快照恢复；不能暴露原始套接字或任意地址。当前仅落实可替换边界，不宣称已获得进程迁移的性能收益。

| 目录 | 职责 |
|---|---|
| `StudioClient/desktop/main` | 应用协议、组合窗口、诊断、状态导入、独立退出观察 |
| `StudioClient/desktop/preload` | 受限 bridge、事件确认、字体枚举 |
| `StudioClient/desktop/ipc` | 主 frame/来源鉴权、参数校验、请求生命周期和背压 |
| `StudioClient/desktop/transport` | 共享契约、HTTP、SSE、multipart、原子下载 |
| `StudioClient/desktop/service` | 固定资源路径、内置服务拥有关系、SDK 入口 |
| `StudioClient/desktop/browser` | 验证宿主与独立的用户浏览标签管理；各自 Session，受限 CDP／输入屏障只用于验证，用户地址栏不接入验证执行 |
| `StudioClient/desktop/shared` | bridge 类型及偏好白名单 |
| `StudioClient/sidecar` | 桌面专属 Python 启动监督与进程诊断；不是服务业务层 |
| `StudioClient/src/bridge` | 保持 React 业务调用接口，接入新 bridge |

宿主和 renderer 共用 `src/contracts`，不再生成第二份操作目录。当前为 172 个操作、363 个模型、68 个请求校验器；私有浏览器宿主路由不进入普通操作目录。

## 窗口内容布局

外壳由一个覆盖整个视口的 Grid 绘制：顶栏和左侧导航栏均为 44 px，右侧与底部各保留 6 px。四边共用背景，没有相互分隔的边线；会话／设置侧栏和主内容共同包含在内部统一 8 px 圆角、1 px 描边的工作区容器中。内部滚动、侧栏调整尺寸和窄窗浮层不会改变外壳尺寸。

外框与左侧列表采用独立色阶：`--frame-background` 深色为 `#202830`、浅色为 `#e7edf2`；`--sidebar` 深色为 `#1b2127`、浅色为 `#f0f3f6`；正文继续使用 `--base`。会话列表底部不再展示本地任务／关闭服务说明。资源库的权限说明使用原有组件，不受这处会话说明清理影响。

Logo 位于左上角，侧栏开关紧邻 Logo；移除「ZeekAgent CORE」文字及 Explore 卡片。顶部剩余空间作为拖动区域，最小化、最大化／还原、关闭按钮均为 44 × 44 px 的直角矩形，不使用应用控件的统一圆角；继续使用受限的原生窗口命令，拖动区域不覆盖交互控件。左栏保留会话、工作流、资源库、活动，以及语言、主题和设置入口；设置导航仍固定展开。导航栏延伸至窗口底部，语言、主题和设置按钮下沉到底部。各入口采用 36 × 36 px、四周 4 px 留白、8 px 圆角的交互区域；悬停显示中性背景，当前页显示强调背景、实心图标及 `aria-current="page"`。

左侧栏开关依据 `explorer.visible` 与 `aria-expanded` 同步选择实心／空心图标：可见时实心，收起时空心。宽窗手动收起、窄窗自动收起和浮层展开沿用同一个可见状态；设置页继续隐藏该开关并保持导航展开。侧栏删除会话树入口及专属样式和翻译，原会话分叉工具和服务 API 保持既有职责。

内容侧栏顶部显示 ZeekAgent 和右侧的搜索图标；工作区列表标题右侧显示打开文件夹图标。两个入口均复用原图标按钮、延迟提示及可访问名称，不显示文字。移除原工作区筛选、路径及专属组件；列表查询始终覆盖所有工作区，当前会话／草稿的目录归属继续独立保留，分页与目录安全检查不变。

工作区与会话标题位于内容工具栏左侧，设置等页面同样在内容区上方展示路径。底边不承载状态栏或常驻服务标识；连接管理保留在「设置 → 常规 → 管理连接」。初次连接失败、运行中断线或事件流需要恢复时，复用现有 5 秒 Toast 展示简短双语提示；同一次持续故障只提示一次，用户关闭后不会被重试事件反复打断。连接恢复后清除旧连接错误，并允许下一次独立故障再次提示。原始原因、日志与目录诊断继续保留在连接管理中，自动重连、事件游标恢复和任务状态边界不变。

Toast 使用[右上角三条队列](notifications-and-feedback.md)，保留独立倒计时、关闭圆环、浮入、淡出及自动补位；不再占用输入框下方空间。

上下文窗口计数与输出速率放在消息输入框下方右侧，左侧保留命令／Agent 提示；空间不足时换行，指标组继续靠右显示，不按窄窗断点隐藏。查看只读子 Agent 输出时，在对应面板底部显示同一组指标，主输入框仍隐藏。复用原上下文和速率组件、会话键及归属解析；上下文仍是当前会话窗口，输出速率跟随选中的主／子 Agent，不增加第二组轮询或改变请求语义。窄窗浮层限于内部圆角工作区，遮罩不覆盖外部导航、顶栏和状态栏。

## 安全与事件交付

应用固定使用 `studio://app/`，资源解析校验实际路径，拒绝穿越与越界链接。开启 `sandbox`、`contextIsolation` 和 `webSecurity`，关闭 Node integration、webview、任意导航及任意弹窗；生产构建关闭 DevTools。开发模式仅允许固定 Vite 来源。

应用菜单使用[受控的同源桌面子窗口](screen-space-menus.md)，允许超出主窗口，按显示器可用区域决定方向。宿主只放行提前登记的 UUID、固定 `menu-shell.html` URL 与窗口名；子窗口无 preload、Node 或服务 bridge，不能继续创建窗口。既有主窗口 IPC 的 sender／主 frame 校验不变。

每次 IPC 检查指定窗口、主 frame、来源、方法、字段、大小和 UUID。普通请求最多 32 个执行、128 个排队；控制请求单独保留 8 个执行、16 个排队名额；事件订阅 16 个，传输／SDK 4 个执行、8 个排队。排队超过 15 秒明确返回繁忙，取消或切换连接不会执行旧队列。各类 HTTP 使用独立有界 keep-alive 池，退出时销毁；详见[并发容量与验收](../../verification/concurrency.md)。进度和 SSE 每次只允许一个未确认事件，确认包含独立代际与序号。消费超时会明确要求恢复快照，不静默丢消息或积压无界队列。

HTTP 只连接回环 origin，不经过代理或跟随重定向。保留 5 秒连接期限、60 秒普通请求期限、90 秒首条消息创建期限、版本与幂等身份。写操作不自动重发。SSE 增量解码 UTF-8，支持 LF、CR 和 CRLF，收到空行即可交付完整事件。跨分块的字符、多行数据、签名游标、退避和 410 恢复均沿用同一订阅。操作系统拒绝建立连接时显示网络权限提示；上传源或下载目录无法打开时显示文件访问原因。

切换服务后，连接状态、首次事件握手和自动重连都绑定到最新一次连接。已关闭且无人订阅的资源在重新打开时发起新读取，先前请求即使晚返回也无法覆盖新结果。取消客户端请求会停止本地传输，取消服务任务需要显式提交任务操作。

会话、工作区选择和输入框草稿按服务区分：托管服务以数据目录为准，外部服务以地址为准。同一个托管目录换端口后，可以继续编辑原会话的草稿；换成另一个目录，即使复用原端口，也会清除当前选择与操作弹窗，且不会显示上一目录的草稿。归档、停止后删除及清除服务商引用等多步操作绑定到发起时的连接；旧读取或停止回执不能授权在重连后继续写入。

启动预读和侧栏共享同一份会话列表。省略查询参数和传入空参数使用同一个缓存项，已经开始读取时不再为侧栏启动第二次刷新。带工作区、游标或其他筛选条件的列表仍独立读取。

上传读取原生文件选择器返回的真实文件并流式发送。下载写入目标同目录的临时文件，长度和 SHA-256 校验成功、flush 后才替换；失败保留原目标。SDK 仅接受内置目录中的集成标识、inspect/install/upgrade 和代理环境变量名称，拒绝 renderer 提交 Python、脚本、离线包或目录路径。15 项常见接入随包携带哈希锁定、去重的 wheel 资源，安装入口复用原独立环境创建与导入验证；其余接入继续按需下载，手动升级仍须显式保存连接才能生效。

## 进程拥有与退出

`studio_supervisor.py` 先把自身纳入不可继承、kill-on-close 的 Windows Job，再启动既有服务或 SDK 入口，子孙进程继承 Job。父控制管道 EOF、正常停服、启动超时和异常退出均收束拥有的进程树；外部服务不归客户端停止。

独立监视器就绪后，主进程立即调用同一个 `ServiceManager.preconnect()`，让服务启动与 renderer 加载并行；renderer 的默认连接请求领取原 promise，不重复启动服务或写连接偏好。显式修改连接仍串行处理，保存的 external 偏好不会启动本地服务；准备失败由原连接 UI 显示，退出仍等待拥有的服务收尾，即使窗口创建失败也不会遗留子进程。只有服务实际就绪、健康请求和 SSE 握手通过后才显示可用。

正常关闭先取消客户端活动，等待服务优雅停服与日志落盘，保存 Web Storage，关闭组合视图，然后退出宿主。组合视图保存稳定的 WebContents 引用，不能在原生 View 已销毁后再访问其 getter。

独立退出监视器由短暂 Python 启动器拉起。监视器取得父进程句柄后创建本次启动的就绪标记，启动器看到标记即回报就绪。监视器在父进程退出后记录退出码与关闭请求，随后清理就绪和关闭标记。短暂占用就绪文件的读取器不会拖住服务启动。

## 数据与构建

开发/正式服务数据继续分别使用 `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev` 与 `core`；连接文件仍在 `%APPDATA%\dev.zeekagent.studio\connection.json`。Studio 的 Chromium 本地状态使用 `electron-dev` / `electron`，不与旧 WebView 存储混写。普通[浏览器标签](browser-tabs.md)共用独立的非持久用户 Session，应用退出后清空；验证继续逐场景使用空 Session。

旧偏好导入只接受外观、主题、布局、工作流草稿和后台任务观察白名单，校验格式、大小与 SHA-256，冲突时保留已有值；同一导入身份只执行一次，失败回滚。它不复制 Provider 密钥或数据库。

已有 SDK 虚拟环境可能仍引用旧桌面包中的 Python。服务启动前由桌面监督器在 `service.lock` 与 SDK 安装锁下校正 `pyvenv.cfg`：只接受已验证身份、普通路径、相同 Python 精确版本和桌面专属 `core-runtime`。不重装依赖、不改变 SDK 身份、不触碰任务检查点；原子替换后运行解释器探针，失败还原。其他 Python 发行环境、链接文件与版本变化不会被自动重写。该适配位于 `StudioClient/sidecar/studio_sdk_rebase.py`，服务端不感知桌面框架。

Dockview 持久化尺寸扣除了间隙，但恢复接口使用分配尺寸。`layout-serialization.ts` 在恢复时还原间隙份额，避免重复打开逐次漂移；不修改间距、主题或组件布局。启动失败的脱敏原因先落盘，再显示阻塞的原生错误框，避免退出时丢失诊断。

构建使用锁定的 Electron、esbuild 和 electron-builder NSIS。图标沿用原始二进制。随包 Python 在 `desktop-resources/core-runtime`，生成物在 `.dev/studio-client`。装配前检查活动运行时进程，完整复制到同级暂存目录后换名，失败回滚；不再先递归删除正在使用的运行时。安全 fuses 关闭 RunAsNode、NODE_OPTIONS 和命令行 inspect，仅从 ASAR 加载应用并启用完整性校验。

使用方法见[开发指南](../../guides/studio-development.md)，完整 IPC 约束见[桌面协议](../../reference/studio-ipc.md)。

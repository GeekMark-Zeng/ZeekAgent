---
status: current
reviewed: 2026-12-16
---

# 内嵌浏览器标签页

## 用户入口

会话工具栏的“面板布局 → 浏览器”优先打开当前会话正在验证的页面。普通浏览器尚未导航时，标签标题为“新建浏览器标签页 / New browser tab”，导航后显示网页标题，网页缺少标题时显示网址。在地址栏输入 HTTP／HTTPS 地址后按 Enter 导航。未写协议的域名默认补 HTTPS，localhost 和回环开发地址默认补 HTTP。地址栏旁可后退、前进、刷新、停止加载或新建浏览器标签页。每个浏览器标签对应一个真实 Chromium 页面，可在检查器中切换、关闭、拖动、拆分或浮动。

普通页面不要求先运行开发任务或连接模型。新的窗口链接转成受控的浏览器标签，不创建带 Node 权限的外部 Electron 窗口。新建标签放在当前工具组开头，避免窄面板将刚打开的活动标签挤进溢出菜单。最多同时保留 32 个用户浏览标签，防止网页弹窗无限创建 renderer。

每个检查器标签组末尾的“＋”打开“新建标签页 / New tab”。这是选择页，选择“新建浏览器标签页”或“文件预览”后，所选页面占用原位置。文件预览按需展开当前工作区的目录，宽面板将目录放在预览左侧，窄面板将目录放在预览上方。选择文件后可查看文本或常见栅格图片。切换工作区时会中止旧请求，清除选中的路径。目录默认每页 200 项，文本可连续滚动至全文末尾，不再截断到 128 KiB；图片预览上限仍为 2 MiB。HTML、SVG 和脚本按文本显示。接口使用已登记目录的身份及相对路径，拒绝目录穿越、Git 元数据、重解析链接和硬链接。

目录树与会话列表工作区复用同一个展开图标。展开时显示亮色打开文件夹，收起时显示关闭文件夹，鼠标悬停时分别切换为向下或向右的实心三角。文本预览采用铺满内容区的只读代码视图，左侧显示从 1 开始的行号，保留空行，长行通过横向滚动查看，行号栏固定在左侧。源码区域使用代码字体和深浅主题配色。

首次打开源码时按需加载当前 highlight.js 的完整语法集。根据文件名及扩展名选择语法，覆盖常见编程语言、PowerShell、批处理、Dockerfile、Makefile、CMake、TOML、XML 工程文件和 Protobuf 等。客户端只挂载视口附近的行，缓存相邻页，并对这些片段高亮；相邻页作为跨行语法上下文，每行标签独立闭合。跳转到远处时不会为高亮重新读取整份文件，跨越多个未加载页面的注释或字符串不承诺完整语法状态。未知语法及语言资源加载失败时显示可读文本，HTML 源码经过转义。

全文读取使用 `getWorkspacePreview?full=true`，复用变更视图的临时文本索引与每页 64 段的协议。服务首次打开时流式扫描，在内存阈值之后使用临时文件；滚动和 Home／End 跳转只请求邻近页。超过 2,048 字符的单行拆为连续片段，后续片段用续行符显示，原始行号和内容不丢失。空文件和末尾换行保留编辑器空行。索引沿用最多 6 份、15 分钟未使用淘汰及退出清理；首次扫描仍受原有 15 秒读取截止时间与取消信号保护，超时明确报错。

每一页都重新检查登记工作区、目录身份和实际文件身份；分页句柄绑定工作区、相对路径和文件版本。文件发生变化、索引被淘汰或过期时返回 409，界面提供“重新打开文件”，不拼接新旧版本；尚未加载的区域保持空白，直到用户重新打开。旧 API 调用不传 `full=true` 时保留原有有界内联返回，当前文件预览界面始终使用全文分页。服务只增加只读响应字段与参数，不更改数据库、智能体工具权限或恢复行为。

智能体开始验证时，客户端为当前会话打开实际受控的 Chromium 页面。新截图成功登记为产物后，会在单独的“验证预览”面板中展示，可从“面板布局”再次打开。后续浏览器操作在实时标签继续。不同并发执行各自有实时标签，结束时移除。截图预览使用当前会话的最近捕获记录，产物内容按已有访问规则读取。切换或关闭标签只改变显示，验证可继续在后台执行。

验证标签使用相同的图标、标签形态与地址栏，显示实际固定快照 URL，自动运行期间地址只读。原始视口滚动、后台执行及步骤边界后的手动检查保持原有语义。统一的是用户界面；普通浏览与验证仍有独立身份、Session、网络和 IPC 权限，不能通过普通地址栏导航固定验证源，浏览记录也不能成为质量通过证明。完整验证边界见[固定快照浏览器](../core-service/browser-sdk.md)。

同一水平标签组有足够空间时，每个标签保持原宽，内容区为 160 px，含边框为 162 px。空间不足时按同一宽度收窄，最小外宽 80 px。如果仍放不下全部标签，则按能展示的完整标签数分配剩余宽度，横向滚动停在标签边界，溢出菜单可跳转至其余标签。悬停和键盘聚焦均不会改变宽度或移走相邻标签，窄标签复用图标位显示关闭操作。长标题末尾渐隐，提示显示完整标题及面板用途，浏览器提示显示网址。选中、程序打开或调整布局时尽量露出活动标签，用户主动滚动后保留浏览位置。

标签栏使用控件公开的原生滚动模式，活动定位按列表与外层视口的交集计算，并在标签实际挂载或换组后重新绑定；不修改第三方包、窗口位置或页面缩放。隐藏滚动条不影响滚轮、触摸滚动及溢出菜单。

提示的关闭仅跟随所属滚动容器、整个文档、窗口尺寸或焦点变化；独立会话面板的流式自动滚动不会清除工具标签正在等待或已显示的提示。

## 状态和生命周期

浏览器验证打开快照中的 `.txt` 文件时，会直接显示文本。UTF-8 中文和文件里写出的 HTML 标记都按原文呈现。WebKit 的拦截式导航需要编码提示，程序只为文档显示补上 UTF-8 签名。同一页面通过 `fetch` 读取快照文件时仍取得原始字节。[原生文本回归](../../../CoreService/tests/integrations/test_native_browser_sdk.py)

自动验证时，原网页上方有一层独立的输入保护，用户可以观察页面，并在已确认的步骤边界请求接管。如果原网页或保护层意外关闭、崩溃，Studio 会立即收起这一执行的预览。服务保留已确认的检查点并提示核对，其他工作区仍可开始验证。[历史记录 · 真实页面故障对照](../../archive/verification/shared/concurrency-2026-12-15.md#自动验证期间失去输入保护)

如果只有浏览器事件流中断，Studio 会在同一服务连接上自动重新配对。中断中的页面验收保留已确认的步骤，连接恢复后其他工作区可以直接开始新验收。若另一桌面已接替，原桌面会结束重试。[历史记录 · 宿主恢复实测](../../archive/verification/shared/concurrency-2026-12-15.md#浏览器等待回执期间的停止与断线)

从 HyperAgent 工单或某次联合验收打开「验证预览」时，面板使用原会话、Run、代次、进程和输出报告定位证据。服务核对截图步骤与原操作保留的图片产物，只把引用、摘要和文件名交给界面。打开预览后才读取选中的图片。新的浏览器活动在后台登记，用户可以继续查看历史报告。预览支持按步骤选图、适应面板和原尺寸滚动。读取失败可以重试原图；关闭预览或切换到别的图片会释放显示用的对象 URL。[原截图回放用例](../../../CoreService/tests/api/test_hyperagent_browser_delivery.py)

智能体浏览器在领取时就开始跟踪取消。准备临时目录或原生页面失败时，宿主释放本次视图和网络分区上的回调，只向发起验证的工作区报告原因。临时目录和本机路径不会出现在其他会话的浏览器面板中。另一工作区可以继续使用同一宿主。[历史记录 · 真实桌面回放](../../archive/verification/shared/concurrency-2026-12-15.md#浏览器准备失败与迟到的领取回执)

运行中的页面或输入保护层丢失时，该执行立即停止读取快照和等待挂载应用的 HTTP 响应，原故障回执仍可送达。已发出的写入保留核对要求，其他工作区可以继续验收。[历史记录 · 连接释放与故障回执](../../archive/verification/shared/concurrency-2026-12-15.md#浏览器等待回执期间的停止与断线)

每项验证的领取、文件读取、挂载应用请求和回执都绑定原配对与该项执行。取消一个工作区的验证会一并取消它仍在等待的 HTTP 请求。其他工作区保留自己的连接和页面。客户端只接受有效的配对代次和明确允许继续的回执。[历史记录 · 并发连接释放实测](../../archive/verification/shared/concurrency-2026-12-15.md#浏览器等待回执期间的停止与断线)

在工作区会话展开失败的浏览器检查后，可以直接阅读原生回执中的原因。点开「技术信息」才加载该次请求与结果的完整预览。执行轨迹也会在对应工具行显示原因。检查中出现的页面文本和未经确认的原始输出保留在各自的记录中。

每个普通标签持有独立 WebContentsView、导航历史和加载状态。同一应用周期内，用户标签共享专用的非持久 Session，支持同站点常规 Cookie／存储；该 Session 与 Studio、智能体验证及系统浏览器分离。刷新保留当前浏览会话，切到其他工具或设置时隐藏原生表面，不主动刷新、重新导航或重建页面。

布局恢复只保存经过验证的普通面板身份和几何，不保存网页地址、标题或页面参数。验证标签由真实执行状态产生，不持久化其执行 ID、URL 或参数；旧固定预览只在布局迁移中被移除，保留其余面板。重新启动应用恢复为空白普通浏览标签，不自动访问上次网页；仍在执行的验证根据当前会话状态重新呈现，不新建验证操作。当前页的表单、Cookie 和历史不导入智能体检查点。关闭普通标签关闭其页面；关闭验证标签只隐藏页面，场景生命周期继续由原执行控制。退出应用按原恢复边界关闭页面。智能体已完成操作、未知结果和检查点的恢复机制不变。

普通网页和验证页共用原生表面的显示规则。只有可见面板订阅尺寸和遮挡变化。拖动停靠、打开应用对话框或菜单时收起网页。工具提示和通知实际覆盖网页区域时也会临时收起。位于侧栏或网页旁的提示允许原页继续显示。解除遮挡后恢复原页。隐藏请求指向具体执行，已结束标签的迟到请求不会隐藏当前页面。原生矩形必须位于所属窗口内容区。窗口缩放会使旧矩形失效，即使面板尺寸相同，客户端也会重新确认可见区域。

宿主确认当前执行的网页已经就位后，「手动检查」才可点击。接管在当前自动步骤结束时生效。宿主拒绝接管时，原因会显示在网页上方，尺寸变化导致的临时放置错误在网页重新就位后清除。结束人工检查后，需要以新一次自动验证取得正式回执。[遮挡、接管与反馈回归](../../../StudioClient/tests/browser-panel.test.tsx) · [历史记录 · 打包客户端字段核对](../../archive/verification/shared/concurrency-2026-12-15.md#从独立工作区网页返回协调草稿)

手动查看验证页时，隐藏面板会将键盘焦点交还当前 Studio 窗口。Studio 主文档重载、renderer 退出或销毁时，宿主也会收起前台的普通网页或验证页。重新打开验证页时，用户回到同一个 Chromium 页面，保留原来的手动接管状态。[真实桌面回归](../../../StudioClient/tests/browser-host-live.test.ts)

Windows 将每次验证的原网页放在工作台拥有的独立原生窗口中，按所选标签的边界裁切。一个源窗口在切换时长时间无响应，Studio 会回收该执行的进程树，再展示用户选择的工作区。其他正在验证的页面仍可继续；原工作区会收到需要核对进度的故障记录。[实际窗口位置、接管和无响应切换](../../../CoreService/tests/integrations/test_recyclable_browser_host.py)

用 Chromium 的 `--force-device-scale-factor` 启动 Studio 时，工作区验证窗口沿用同一数值。常规启动时两个进程都按 Windows 的显示比例布局。页面内缩放与应用显示比例可以叠加，原始验证视口保持自身尺寸。[历史记录 · 三档显示比例的窗口核对](../../archive/verification/shared/concurrency-2026-12-15.md#独立验证窗口的显示缩放)

自动操作在后台执行时，原网页仍会绘制 Canvas 和动画。宿主只在动作执行期间以零透明度维持原生绘制，鼠标穿透，键盘焦点留给用户。动作结算后收起窗口。用户打开实时标签时看到的是同一页，因此同场景的输入、存储和视口仍然连续。Studio 意外退出后，下一次启动会按原进程和目录身份回收废弃的私有配置。[后台绘制与回收](../../../StudioClient/desktop/browser/worker-presentation.ts)

如果在使用其他窗口时预览被收起，当前窗口继续接收输入。下次返回 Studio 时，宿主根据当时显示的页面恢复键盘焦点。已收起网页的输入会回到 Studio；期间重新打开并获得焦点的网页可以继续输入。多次后台收起共用一次窗口激活检查。[窗口焦点处理](../../../StudioClient/desktop/browser/window-lifecycle.ts)

## 权限边界

用户浏览允许正常网页网络访问，其权限不授予智能体的固定快照执行。所有用户页显式启用 renderer sandbox、context isolation、webSecurity，禁用 Node、worker Node、子 frame Node、Studio preload、DevTools 及 webview。可信 Studio 主 frame 才能调用浏览 IPC，网页拿不到 `zeekDesktop`、服务配对密钥、SDK 或任意脚本执行入口。Session 权限和下载默认拒绝，不绕过证书或浏览器安全检查。

地址栏、页面导航、重定向、新窗口和资源请求均经过宿主准入。拒绝宿主文件、`studio:`、`javascript:`、任意系统协议及固定验证源；资源中的常规 data／blob 按网页语义处理，不允许作为地址栏网页打开。已连接的 ZeekAgent 服务 origin 不得成为浏览目的地；本机服务使用的专属端口同时拒绝别名、WebSocket 或 DNS 重绑定入口，仍可访问其他端口的本地开发站点。服务连接变化时追加保护原有服务身份。端口保护也适用于显式或隐式的 80／443；如果把服务配置在这些通用端口，对应端口的普通网站同样会被拒绝，因此正常开发服务使用专属回环端口。

此版本提供基本网页浏览和多标签能力，不提供浏览器扩展、密码管理或下载管理。权限申请不会自动批准；浏览器浏览行为不被登记为智能体文件写入、验证断言或已完成操作。

只有已配对的自动验证场景含 `browser_tap` 时，宿主才在该次执行独占的页面启用单指触摸。原生输入屏障、步骤确认、取消和接管规则不变。其他执行及用户普通网页不继承触摸设置或页面存储。宿主只向工作页面发送输入，触摸判定由隔离观察器完成，参数与证据见[浏览器验证](../core-service/browser-sdk.md#原生单指点按和恢复验证)。

自动化验证场景运行期间接管 Chromium 文件选择事件，避免点击上传控件后弹出原生文件窗口并阻塞客户端。实际文件仍只能由受控 `browser_upload` 提供，场景结束恢复监听器；用户普通浏览器标签的文件选择行为不变。真实 Electron 回归核对窗口仍可操作、实际上传字节和监听器清理，并保留原对话框、取消与下载边界检查。

## 实现位置与通信

| 代码 | 职责 |
|---|---|
| `StudioClient/desktop/browser/tabs.ts` | 用户页面、独立 Session、网络准入、导航、弹窗归属及退出清理 |
| `StudioClient/desktop/browser/host.ts`、`execution-channel.ts` | 宿主配对、事件订阅、验证领取，以及绑定到单次执行的资源、应用和回执请求 |
| `StudioClient/desktop/browser/native-executions.ts` | 运行已领取的验证，在同一原生页面上处理预览、输入接管、截图及页面释放 |
| `StudioClient/desktop/browser/isolated-executions.ts`、`worker-process.ts`、`worker-scratch.ts` | 在 Studio 中绑定每次执行的管道、显示范围、回执与临时目录归属 |
| `StudioClient/sidecar/studio_browser_worker.py`、`desktop/browser/worker.ts` | 启动同一客户端的验证进程、绑定原生窗口，并在退出时回收整个 Chromium 进程树 |
| `StudioClient/desktop/browser/tab-contract.ts` | 标签身份、地址、矩形和具名请求的共享纯合同，拒绝额外参数 |
| `StudioClient/desktop/shared/bridge.ts`、`preload/index.ts` | 可选 `browsing` 接口和状态／新标签事件，不暴露原始 IPC |
| `StudioClient/desktop/ipc/host.ts`、`validation.ts` | 固定 Studio 主 frame 鉴权、请求校验和服务地址保护 |
| `StudioClient/src/features/browser/BrowserPanel.tsx` | 地址栏、加载／错误与单个普通标签的控制 |
| `StudioClient/src/features/browser/VerificationPreview.tsx` | 当前会话的截图产物预览 |
| `StudioClient/src/features/workspaces/WorkspaceFilePreview.tsx` | 当前工作区的目录树和只读文件内容 |
| `StudioClient/src/features/workspaces/FileSourceView.tsx`、`src/features/changes/ChangeTextViewer.tsx`、`src/code-format.ts` | 共用虚拟视口与分页缓存、行号、片段高亮、文件语言识别和延迟语法加载 |
| `CoreService/src/modules/service/internal/application/workspace_change_views.py` | 组合工作区准入、文件能力与文本索引，绑定每页的文件版本 |
| `CoreService/src/modules/storage/internal/application/change_documents.py` | 工作区文本与变更视图共用的临时索引、长行分段与淘汰 |
| `StudioClient/src/features/shared/FolderDisclosureIcon.tsx` | 文件树与会话列表共用的文件夹和悬停三角 |
| `StudioClient/src/features/browser/AgentBrowserPanel.tsx` | 单个真实验证页面的浏览器标签、只读地址、原始视口和接管 |
| `StudioClient/src/features/browser/agent-browser-tabs.ts`、`agent-browser-id.ts` | 当前会话自动打开、并发页面区分、切换不抢焦点与临时身份 |
| `StudioClient/src/features/browser/use-browser-surface.ts` | 两种页面共用的原生表面尺寸、遮挡及拖动协调 |
| `StudioClient/src/features/docking` | 普通／执行标签、活动标签可见性、统一形态、临时页过滤与旧布局迁移 |

协议仍为版本 1，握手增量声明 `browser-tabs-v1`，与 `browser-preview-v1` 分开。`browsing.request` 只接受 state／create／navigate／back／forward／reload／stop／display／close。状态事件仅传递标题、地址、加载和历史可用性；新窗口事件只携带已由宿主创建的用户标签 ID。用户标签 ID 不能代替验证执行 ID，反之亦然。宿主校验后才调用公开 Electron API，不向服务端增加浏览工具、持久表或路由，开发数据库不变。

Electron 官方公开 API：[WebContentsView](https://www.electronjs.org/docs/latest/api/web-contents-view)、[NavigationHistory](https://www.electronjs.org/docs/latest/api/navigation-history)。安全配置依据[Electron 安全指南](https://www.electronjs.org/docs/latest/tutorial/security)核对；普通浏览初始接入见[多标签验收记录](../../archive/verification/studio-client/browser-tabs-2026-11-02.md)，当前统一标签、活动可见性与真实会话验证的范围见[统一标签验收记录](../../archive/verification/studio-client/unified-browser-tabs-2026-11-03.md)，不以实现说明代替实测。

另通过 Computer Use 提交双关港口装箱游戏的真实开发任务，检查集成 Chromium 的键盘、指针、窄屏、暂停、撤销、存档刷新和结束截图，并在重建后从同一检查点继续。任务发现的问题、源代码补修、耗时限制和恢复身份核对见[真实开发记录](../../archive/verification/studio-client/chromium-real-task-2026-11-02.md)；普通浏览多标签与自动验证仍采用各自的权限和证据边界。

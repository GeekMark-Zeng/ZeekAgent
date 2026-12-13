---
status: current
reviewed: 2026-12-13
---

# 菜单定位与桌面弹出层

应用拥有的菜单以锚点所在显示器的可用区域定位，允许超出主窗口。系统任务栏不计入可用区域；不按侧栏、内容面板或应用窗口边缘提前翻转。

| 右侧可放下 | 下方可放下 | 方向 |
|---|---|---|
| 是 | 是 | 右下 |
| 否 | 是 | 左下 |
| 是 | 否 | 右上 |
| 否 | 否 | 左上 |

右下／右上展开时，菜单可见左边框与锚点左边缘对齐；右侧不足而转为左下／左上时，菜单可见右边框与锚点右边缘对齐。菜单与锚点仅在垂直方向相隔 8 CSS px，显示器边缘至少留 8 CSS px，按窗口缩放换算为桌面 DIP。横纵方向独立判断；不把按钮宽度或阴影留白叠加到水平起点，不按空白面积选择偏好。菜单超过整个可用区域时约束尺寸并在内部滚动，最后钳位到可用区域。

## 实现归属

| 文件 | 职责 |
|---|---|
| `desktop/shared/menus.ts` | 纯几何规则与消息类型 |
| `desktop/ipc/menu-validation.ts` | UUID、有限尺寸与严格字段白名单 |
| `desktop/main/menus.ts` | 显示器换算、原生窗口拥有关系与清理 |
| `desktop/preload/index.ts` | 具名 configure／show／close 和关闭通知 |
| `public/menu-shell.html` | 无脚本、无 preload 的固定同源菜单壳 |
| `features/shared/menu-surface.ts` | 同源窗口、样式同步、取消与清理 |
| `features/shared/use-menu-surface.ts` | React Portal、动态内容测量与显示时机 |
| [DockOverflowMenu.tsx](../../../StudioClient/src/features/docking/DockOverflowMenu.tsx) | 依据当前标签栏的裁切范围生成溢出菜单，用面板 API 激活或关闭原标签 |

宿主合并所属窗口内容坐标、组合 View 的顶部偏移、renderer 缩放及显示器原点，使用 `screen.getDisplayMatching(anchor).workArea` 定位。负显示器原点和缩放由单元测试覆盖，本次未实测混合 DPI 多显示器。

普通菜单、工作区操作、模型／权限／字体选择器、非模态 Schema 枚举及标签溢出列表共用该机制。移除旧 `align`、原生 select 分支和 `menuSelects` 开关；原模型 datalist 改为共用菜单，仍允许自由输入模型引用。

通用操作弹窗的正文枚举和资源引用搜索使用同一套菜单控件，在当前窗口内定位。这样切换传输方式、搜索后退出等操作都在同一个窗口中完成。带输入框的搜索按整行输入区域的边缘及宽度定位，键盘焦点返回触发按钮。菜单打开时，搜索框和触发按钮都先处理 Esc，避免同时关闭底层表单。普通窗口外菜单仍保留原生弹出层及原有 IPC 边界。[表单与菜单定位回归](../../../StudioClient/tests/desktop-resource-form-live.test.ts)

固定操作的图标由资源和动作共同决定。HyperAgent 的会话列表使用列表标识，对话轮次使用历史图标，用户输入使用输入框图标。[操作图标回归](../../../StudioClient/tests/menu-icons.test.tsx)

React 菜单内容和回调由主界面管理，业务动作和服务连接各自保留原来的实例。菜单优先复制已加载的可信 CSSOM 规则，同步主题、语言、字号和字体。含 import、相对资源 URL 或不可读规则的样式保留原绝对 stylesheet URL，等待样式支持取消和超时。

标签栏仍由 Dockview 控制排序、宽度、溢出数量与面板生命周期。打开溢出菜单时，客户端只为当前组未能完整显示的标签创建临时按钮，关闭后释放菜单。原标签节点和尺寸监听留在主窗口。临时检查器中不提供单个标签的关闭操作。可用方向键、Home 与 End 选择，Enter 或空格执行，Escape 关闭并将焦点还给原入口。[跨窗口关闭与回收回归](../../../StudioClient/tests/desktop-dock-menu-live.test.ts)

每个窗口各自观察本窗口的锚点或内容尺寸。同一帧的尺寸通知和内容变化合并测量，关闭时取消未执行的测量。相同尺寸的重复通知不使正在等待的宿主尺寸回执失效。[动态菜单测试](../../../StudioClient/tests/menu-surface.test.tsx)

命令／技能／Agent 建议使用不激活窗口，保留输入焦点、IME、方向键和 Enter 语义。ARIA 引用不能跨文档，因此主文档保留仅供辅助技术使用的选项投影，可见菜单使用独立 ID。

菜单选项焦点显示由实际输入方式控制，避免新桌面文档将自动聚焦误判为键盘操作。鼠标打开仍把焦点交给选中项或首个可用项，但不绘制焦点环或焦点背景，只有实际悬停项显示悬停背景；方向键、Tab、Enter 等键盘操作恢复清晰轮廓及未选中项的焦点背景。鼠标移动或按下后恢复指针状态，清除旧键盘焦点的视觉高亮。真实选中项仍保留选中背景和勾号，搜索输入框及原焦点归还语义不变。

无标题、无搜索框的紧凑菜单，选项区四周统一留白 6 CSS px。带标题或搜索框的菜单保留原分区间距。短菜单不预留空滚动槽；内容超出高度限制时仍正常出现滚动条。会话列表和设置列表的滚动槽规则独立保留。

浏览器预览没有桌面能力时，使用同一几何规则约束到浏览器视口。搜索、确认和文件预览仍是模态对话框；系统文件选择器内部控件由 Windows 管理。

## 生命周期与边界

菜单身份先登记再开窗；内容与样式准备好前不显示。搜索、分页和动态页脚调整同一窗口，保留输入和回调，不重复执行操作。异步创建被取消时销毁待创建身份，迟到结果不能重新开窗。

选择、Esc、外部点击、失焦、主窗口移动／缩放／最小化、导航、renderer 异常及退出时清理拥有的菜单与嵌套菜单。原生目录选择器临时取得焦点时，沿用原 `closeOnWindowBlur` 策略，保留目录返回值需要的控件状态。打开失败显示简短 Toast，诊断仅记错误类别与调用栈，不重发业务操作。

- 只有原主 renderer、原主 frame 和原受信来源可调用 IPC；菜单子窗口没有 `zeekDesktop` bridge。
- 请求仅接受几何与行为字段，拒绝自定义 URL、路径、preload 和 webPreferences。开窗时再次核对 UUID、固定地址、窗口名、有效期、父子关系和空 features。
- 菜单开启 sandbox、contextIsolation、webSecurity；关闭 Node、webview、继续开窗和越界导航；生产模式关闭 DevTools。
- 主窗口最多拥有八个已登记／打开的菜单。未打开身份短期失效，失败和生命周期变化主动清理。
- 不新增 CoreService 接口、数据库字段或 Agent 权限，不调整文件归属、隔离、质量门禁和检查点规则。

同源开窗及宿主选项优先级参考 [Electron 官方说明](https://www.electronjs.org/docs/latest/api/window-open)。固定壳避免了 `about:blank` 继承 preload 且不能覆盖其 Web Preferences 的特殊行为。菜单不配置 `preload`，而不是传空字符串：后者会被 Electron 当作无效相对路径并记录错误。Electron 的非空白页面子窗口只继承指定的安全偏好，不继承父窗口 preload；菜单仍无服务 bridge，主窗口 IPC 的来源校验保持不变，参见 [Electron 45 实现](https://github.com/electron/electron/blob/v45.0.0/lib/browser/guest-window-manager.ts)。

测试与实窗证据见[验收记录](../../archive/verification/studio-client/screen-space-menus-2026-10-27.md)。

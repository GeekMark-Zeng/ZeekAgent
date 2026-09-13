# 视觉与交互验收

以用户已选定并体验的 Precision Console 原型为基准。保留原型的配色、Phosphor 图标、导航栏、会话栏、工作台、检查器、输出区、设置及工作流样式；替换演示数据和模拟动作。

## 对照方法与结果

将原型截图和正式前端截图放在同一次对照输入中检查。主要设置页采用同一个浏览器标签页、1440×1024、英文、浅色、Inter UI 字体和 Fira Code 字体；代码语言选 Rust。

| 项目 | 结果 |
|---|---|
| 设置页标题、标签、外观卡片、表单和预览 | 已修复多余 32px 外边距及错误的主题卡片嵌套结构 |
| 主题卡片尺寸 | 原型和正式界面均为 434×99px；左侧 x=316px |
| 设置页标题区域 | 同为约 146.44px 高；页面框架边界产生约 1px 垂直差异 |
| 深色／浅色、中文／英文 | 实际切换并截图，字体与代码预览能够立即切换 |
| 图标提示 | 左侧 Activity 提示实测右侧间距 6px，垂直中心偏差 0；1000ms 延迟有展示测试覆盖 |
| 生产包 | 从 Vite 生产预览加载，工作流延迟加载后渲染两节点草稿，无控制台错误 |
| 页面宽度 | 实测 1280×720 和 1440×1024 无文档级横向溢出 |
| 键盘 | 对话框初始焦点、Tab 循环、Escape 与返回触发按钮由测试覆盖 |
| 长文本与 diff | 最后定向修复多行 Agent 指令及 hunk 中的真实文件行号 |

正式页面用真实服务状态取代模拟会话、连接、计费数值和导览；完整服务操作增加统一的「更多操作」、契约表单和异步结果区。原型中的模拟成功提示不进入正式运行流程。

## 证据

- [原型设置页](reference-settings.png)
- [正式浅色设置页](studio-settings-light.png)
- [正式深色中文设置页](studio-settings-dark.png)
- [提示位置](studio-tooltip.png)
- [工作流生产模块](studio-workflow-dark.png)
- [较小视口](studio-compact.png)
- [已确认的工作台基线](approved-workbench.png)

S08 的原生窗口自动操作因 Computer Use 应用访问授权超时未完成；窗口创建／进程启动检查已通过。该阶段的浏览器视口覆盖没有稳定应用到所有标签页，因此仅记录实际测得的尺寸。真实服务消息及业务行为以 [联调记录](../testing.md) 为依据，没有为截图制造成功数据。

## S10：一体化标题栏

系统标题栏已移除，原有顶部导航保持 57px 高，窗口控件与导航均从 y=0 开始，右边缘贴齐内容。品牌、导航与窗口操作处于同一个内容区域，没有新增一行标题栏。

- [深色顶部截图](window-integrated-dark.png)
- [浅色顶部截图](window-integrated-light.png)

截图来自真实 Tauri WebView，截取顶部 1440×140px。通过独立调试窗口验证原生最大化／还原、双击标题、最小化、弹窗下控件层级和正常关闭。另以 800px WebView 视口验证标题区域没有横向溢出，鼠标悬停提示距按钮 6px；这不扩展为全部页面的 800×600 实机验收。

## S11：工作区与新建会话

- 新建会话弹窗宽 620px，正文四边留白 24px，底部上下 16px／左右 24px；工作区名称、目录路径、标题、执行模式按顺序排列，Agent 与模型收在可展开区域。
- 首页提供带文字的「打开文件夹」主入口，侧栏提供带延迟提示的文件夹图标；实际界面同时显示所选工作区名称和目录。
- 800×600 下文档无横向溢出；弹窗正文可滚动，底部按钮保留在可见区域。中文及长目录路径保持在内容边界内。
- 截图来自真实 Tauri WebView 和隔离测试服务。目录通过 Rust Channel 注册，会话经实际表单创建；系统目录选择器的自动确认限制见 [测试说明](../testing.md)。

[深色首页](workspace-home-dark.png) · [浅色首页](workspace-home-light.png) · [深色弹窗](session-create-dark.png) · [浅色弹窗](session-create-light.png) · [高级字段](session-create-advanced.png) · [中文弹窗](session-create-zh.png) · [800×600 弹窗](session-create-compact.png)

## S12：Provider 认证输入

创建窗口宽 700px，直接展示 API Key 密码框、独立认证区域和保存范围；模型高级配置可展开。内边距延续 24px 标准，英文与中文都可见密码输入，800×600 正文可滚动、底部按钮保持可见。

[深色](provider-api-key-dark.png) · [浅色](provider-api-key-light.png) · [中文](provider-api-key-zh.png) · [800×600](provider-api-key-compact.png)

截图来自真实 Tauri 程序，填入密钥前保存，避免包含秘密。真实凭据写入、Provider 绑定、密文核验及测试钥匙环清理见 [测试说明](../testing.md)。

## S13：输入区 Workspace 标记

通过 inline-flex 将盾牌与文字垂直居中，字号设为 12px，标记与相邻附件按钮同为 29px 高。实测中心线偏差为 0；控件间距 8px，图标与文字间距 6px。保留原有主题、标签含义及按钮行为。

[深色](composer-workspace-dark.png) · [浅色](composer-workspace-light.png) · [800×600 中文](composer-workspace-compact.png)

窄视口截图关闭了已有的上下文检查器，以显示完整输入区；这不代表本次修改了检查器布局。

## S14：共享窗口与思考强度

模型编辑器保持既有布局和主题，容量配置只显示总上下文窗口与最大输出 Token。思考能力打开后展示支持档位和强度：有声明时使用选择框，没有声明时允许输入明确值；模型创建表单复用相同字段。旧模型转换草稿有提示，未把旧输入预算直接改名为总窗口。

[深色模型编辑](model-settings-dark.png) · [浅色模型编辑](model-settings-light.png) · [中文模型编辑](model-settings-zh.png) · [Provider 创建内的模型字段](model-create-fields.png)

截图来自 1440×1100 的真实 Tauri WebView。保存和读回由实际 Rust／CoreService 链路完成，不包含外部模型调用；本节没有新增窄视口验收结论。

## S15：输入区模式与模型菜单

模式与模型按钮位于发送按钮左侧，按钮高 29px、圆角 9px，弹出菜单圆角 12px。模型菜单宽 320px，包含搜索、服务商分组和当前选中标记；模式菜单宽 260px，附简短功能说明。运行中的引导／排队选择沿用同一组件。

真实 WebView 在 1440×960 深浅主题中测得选择器与发送按钮 y 坐标均为 719px、高 29px，模型与发送按钮间距为 8px，菜单底边距触发按钮为 8px。800×600 中文视口中按钮 y=359px，菜单位于 x=420px、y=38px、宽 320px，仍相距 8px；页面宽度和 scrollWidth 均为 800px，工具栏没有横向溢出。窄视口关闭检查器后验证。

[深色模型菜单](composer-picker-dark.png) · [浅色模型菜单](composer-picker-light.png) · [800×600 中文模型菜单](composer-picker-compact.png) · [中文模式菜单](composer-mode-compact.png)

截图使用独立 profile 和本地测试 Provider，不包含用户凭据或外部模型请求。搜索后按 Enter 选择模型、方向键选择 Plan、Esc 恢复焦点均在真实 WebView 验证；模型和模式从 CoreService 读回确认，详见 [测试说明](../testing.md)。

## S17：内置 Provider 目录与快速接入

目录与已配置实例使用独立标签，卡片沿用主题变量、12px 圆角、图标与主按钮。提供名称搜索、可用／待适配筛选、真实目录修订和内置详情入口。

快速接入弹窗宽 700px、正文留白 24px。有预设的接入，未填写的必填输入只有 API Key，地址／协议／模型可在高级设置修改；SDK 接入明确标出安装动作。800×600 中文窗口中弹窗范围 x=46.5–746.5px，底部按钮可见，文档没有横向溢出。

[深色目录](builtin-providers-dark.png) · [浅色目录](builtin-providers-light.png) · [API Key 快速连接](builtin-connect-light.png) · [SDK 接入](builtin-connect-sdk-dark.png) · [800×600 中文](builtin-connect-compact.png)

截图来自真实桌面，保存于输入测试密钥之前。加密凭据绑定、环境检查、模型声明读回和退出清理见 [测试说明](../testing.md)。

## S18：固定窗口框架

标题栏、导航和底部状态栏始终留在窗口内，消息、上下文和设置等内容区各自滚动。调整到 1200×750 及更矮的 1440×520 等视口后，原本出现的整页上移与额外空白消失；最终程序中五种视口均保持标题栏 y=0、整页 scrollY=0。

[深色长内容](viewport-dark.png) · [浅色长内容](viewport-light.png) · [800×600 中文弹窗滚动](viewport-modal-compact.png)

截图使用隔离会话及仅用于布局的长文本，不是模型生成记录。弹窗正文滚到下部时，标题与底部操作仍保持可见，窗口关闭按钮可点击。

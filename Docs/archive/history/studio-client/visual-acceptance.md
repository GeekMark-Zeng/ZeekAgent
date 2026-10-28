---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# Visual Acceptance

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

Current implementation and accepted rules are maintained in the current guides. The following sections retain unique source evidence and stage-specific numbers.

<a id="design-qa"></a>

## 视觉与交互验收

Source: `StudioClient/docs/design/design-qa.md`.


以用户已选定并体验的 Precision Console 原型为基准。保留原型的配色、Phosphor 图标、导航栏、会话栏、工作台、检查器、输出区、设置及工作流样式；替换演示数据和模拟动作。

### 对照方法与结果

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

### 证据

- [原型设置页](../../design/studio-client/assets/reference-settings.png)
- [正式浅色设置页](../../design/studio-client/assets/studio-settings-light.png)
- [正式深色中文设置页](../../design/studio-client/assets/studio-settings-dark.png)
- [提示位置](../../design/studio-client/assets/studio-tooltip.png)
- [工作流生产模块](../../design/studio-client/assets/studio-workflow-dark.png)
- [较小视口](../../design/studio-client/assets/studio-compact.png)
- [已确认的工作台基线](../../design/studio-client/assets/approved-workbench.png)

S08 的原生窗口自动操作因 Computer Use 应用访问授权超时未完成；窗口创建／进程启动检查已通过。该阶段的浏览器视口覆盖没有稳定应用到所有标签页，因此仅记录实际测得的尺寸。真实服务消息及业务行为以 [联调记录](implementation.md) 为依据，没有为截图制造成功数据。

### S10：一体化标题栏

系统标题栏已移除，原有顶部导航保持 57px 高，窗口控件与导航均从 y=0 开始，右边缘贴齐内容。品牌、导航与窗口操作处于同一个内容区域，没有新增一行标题栏。

- [深色顶部截图](../../design/studio-client/assets/window-integrated-dark.png)
- [浅色顶部截图](../../design/studio-client/assets/window-integrated-light.png)

截图来自真实 Tauri WebView，截取顶部 1440×140px。通过独立调试窗口验证原生最大化／还原、双击标题、最小化、弹窗下控件层级和正常关闭。另以 800px WebView 视口验证标题区域没有横向溢出，鼠标悬停提示距按钮 6px；这不扩展为全部页面的 800×600 实机验收。

### S11：工作区与新建会话

- 新建会话弹窗宽 620px，正文四边留白 24px，底部上下 16px／左右 24px；工作区名称、目录路径、标题、执行模式按顺序排列，Agent 与模型收在可展开区域。
- 首页提供带文字的「打开文件夹」主入口，侧栏提供带延迟提示的文件夹图标；实际界面同时显示所选工作区名称和目录。
- 800×600 下文档无横向溢出；弹窗正文可滚动，底部按钮保留在可见区域。中文及长目录路径保持在内容边界内。
- 截图来自真实 Tauri WebView 和隔离测试服务。目录通过 Rust Channel 注册，会话经实际表单创建；系统目录选择器的自动确认限制见 [测试说明](implementation.md)。

[深色首页](../../design/studio-client/assets/workspace-home-dark.png) · [浅色首页](../../design/studio-client/assets/workspace-home-light.png) · [深色弹窗](../../design/studio-client/assets/session-create-dark.png) · [浅色弹窗](../../design/studio-client/assets/session-create-light.png) · [高级字段](../../design/studio-client/assets/session-create-advanced.png) · [中文弹窗](../../design/studio-client/assets/session-create-zh.png) · [800×600 弹窗](../../design/studio-client/assets/session-create-compact.png)

### S12：Provider 认证输入

创建窗口宽 700px，直接展示 API Key 密码框、独立认证区域和保存范围；模型高级配置可展开。内边距延续 24px 标准，英文与中文都可见密码输入，800×600 正文可滚动、底部按钮保持可见。

[深色](../../design/studio-client/assets/provider-api-key-dark.png) · [浅色](../../design/studio-client/assets/provider-api-key-light.png) · [中文](../../design/studio-client/assets/provider-api-key-zh.png) · [800×600](../../design/studio-client/assets/provider-api-key-compact.png)

截图来自真实 Tauri 程序，填入密钥前保存，避免包含秘密。真实凭据写入、Provider 绑定、密文核验及测试钥匙环清理见 [测试说明](implementation.md)。

### S13：输入区 Workspace 标记

通过 inline-flex 将盾牌与文字垂直居中，字号设为 12px，标记与相邻附件按钮同为 29px 高。实测中心线偏差为 0；控件间距 8px，图标与文字间距 6px。保留原有主题、标签含义及按钮行为。

[深色](../../design/studio-client/assets/composer-workspace-dark.png) · [浅色](../../design/studio-client/assets/composer-workspace-light.png) · [800×600 中文](../../design/studio-client/assets/composer-workspace-compact.png)

窄视口截图关闭了已有的上下文检查器，以显示完整输入区；这不代表本次修改了检查器布局。

### S14：共享窗口与思考强度

模型编辑器保持既有布局和主题，容量配置只显示总上下文窗口与最大输出 Token。思考能力打开后展示支持档位和强度：有声明时使用选择框，没有声明时允许输入明确值；模型创建表单复用相同字段。旧模型转换草稿有提示，未把旧输入预算直接改名为总窗口。

[深色模型编辑](../../design/studio-client/assets/model-settings-dark.png) · [浅色模型编辑](../../design/studio-client/assets/model-settings-light.png) · [中文模型编辑](../../design/studio-client/assets/model-settings-zh.png) · [Provider 创建内的模型字段](../../design/studio-client/assets/model-create-fields.png)

截图来自 1440×1100 的真实 Tauri WebView。保存和读回由实际 Rust／CoreService 链路完成，不包含外部模型调用；本节没有新增窄视口验收结论。

### S15：输入区模式与模型菜单

模式与模型按钮位于发送按钮左侧，按钮高 29px、圆角 9px，弹出菜单圆角 12px。模型菜单宽 320px，包含搜索、服务商分组和当前选中标记；模式菜单宽 260px，附简短功能说明。运行中的引导／排队选择沿用同一组件。

真实 WebView 在 1440×960 深浅主题中测得选择器与发送按钮 y 坐标均为 719px、高 29px，模型与发送按钮间距为 8px，菜单底边距触发按钮为 8px。800×600 中文视口中按钮 y=359px，菜单位于 x=420px、y=38px、宽 320px，仍相距 8px；页面宽度和 scrollWidth 均为 800px，工具栏没有横向溢出。窄视口关闭检查器后验证。

[深色模型菜单](../../design/studio-client/assets/composer-picker-dark.png) · [浅色模型菜单](../../design/studio-client/assets/composer-picker-light.png) · [800×600 中文模型菜单](../../design/studio-client/assets/composer-picker-compact.png) · [中文模式菜单](../../design/studio-client/assets/composer-mode-compact.png)

截图使用独立 profile 和本地测试 Provider，不包含用户凭据或外部模型请求。搜索后按 Enter 选择模型、方向键选择 Plan、Esc 恢复焦点均在真实 WebView 验证；模型和模式从 CoreService 读回确认，详见 [测试说明](implementation.md)。

### S17：内置 Provider 目录与快速接入

目录与已配置实例使用独立标签，卡片沿用主题变量、12px 圆角、图标与主按钮。提供名称搜索、可用／待适配筛选、真实目录修订和内置详情入口。

快速接入弹窗宽 700px、正文留白 24px。有预设的接入，未填写的必填输入只有 API Key，地址／协议／模型可在高级设置修改；SDK 接入明确标出安装动作。800×600 中文窗口中弹窗范围 x=46.5–746.5px，底部按钮可见，文档没有横向溢出。

[深色目录](../../design/studio-client/assets/builtin-providers-dark.png) · [浅色目录](../../design/studio-client/assets/builtin-providers-light.png) · [API Key 快速连接](../../design/studio-client/assets/builtin-connect-light.png) · [SDK 接入](../../design/studio-client/assets/builtin-connect-sdk-dark.png) · [800×600 中文](../../design/studio-client/assets/builtin-connect-compact.png)

截图来自真实桌面，保存于输入测试密钥之前。加密凭据绑定、环境检查、模型声明读回和退出清理见 [测试说明](implementation.md)。

### S18：固定窗口框架

标题栏、导航和底部状态栏始终留在窗口内，消息、上下文和设置等内容区各自滚动。调整到 1200×750 及更矮的 1440×520 等视口后，原本出现的整页上移与额外空白消失；最终程序中五种视口均保持标题栏 y=0、整页 scrollY=0。

[深色长内容](../../design/studio-client/assets/viewport-dark.png) · [浅色长内容](../../design/studio-client/assets/viewport-light.png) · [800×600 中文弹窗滚动](../../design/studio-client/assets/viewport-modal-compact.png)

截图使用隔离会话及仅用于布局的长文本，不是模型生成记录。弹窗正文滚到下部时，标题与底部操作仍保持可见，窗口关闭按钮可点击。

### S19：自由停靠面板

默认仍为对话左侧、检查面板右侧、输出组底部。各组共用 38px 标签栏、蓝色活动标识、4px 可拖动分隔线，颜色与字体沿用客户端设置。标签的关闭按钮在悬停／聚焦后出现，图标菜单和拖动提示沿用原有约 1 秒延迟。

[默认布局](../../design/studio-client/assets/docking-default.png) · [深色自由布局](../../design/studio-client/assets/docking-dark.png) · [浅色自由布局](../../design/studio-client/assets/docking-light.png) · [800×600 中文](../../design/studio-client/assets/docking-compact.png)

截图来自最终桌面生产程序的独立会话；草稿只用于验证移动期间的保留，没有发送给模型。变更拖到左侧、输出合并到右侧、上下文浮动后，布局可在重新启动程序后恢复。800×600 中浮动窗口仍在可视区域内；分栏极窄时可用面板菜单最大化。

实际分隔线将对话宽度从 576px 调到 641px，浮动窗口移动后可从 300×300px 扩到约 372×354px。恢复默认不会丢失同一会话的未发送草稿。窗口外壳仍保持固定。

### S20：工作流拖动可见性

保留既有工作流界面，只修复拖动时节点和连线反复隐藏的问题。最终程序中连续拖动三次，161 个采样帧没有隐藏节点或缺失连线，缩放和平移不被重置；在 800×600 以及 Canvas／YAML 切换、刷新后仍可查看移动后的图。

[深色拖动后](../../design/studio-client/assets/workflow-drag-dark.png) · [浅色拖动后](../../design/studio-client/assets/workflow-drag-light.png)

截图来自独立测试草稿，没有执行工作流或调用模型。测试覆盖移动坐标持久化，测量尺寸与拖动状态只留在画布内。

### S21：画布填充剩余空间

画布不再使用固定高度。1920×1200 中从 440px 扩为约 730px，调试栏贴近内容底部并保留 16px 间距。1440×1024、1200×900 同样随可用高度缩放；800×600 保留 320px 最小编辑区域，可滚动查看调试栏。

[深色大画布](../../design/studio-client/assets/workflow-height-dark.png) · [浅色大画布](../../design/studio-client/assets/workflow-height-light.png) · [中文紧凑窗口](../../design/studio-client/assets/workflow-height-compact.png)

截图使用隔离工作流草稿。节点位置未修改，紧凑窗口使用「适应视图」查看图形，Document 与节点属性仍在各自区域内滚动。

### S22：云身份、目标与本机协议

沿用既有弹窗布局和双主题；目标／身份使用独立圆角区块，长表单在内容区滚动。Azure CLI 切换后隐藏 Key，显示租户、路径及独立 SDK；Watsonx 保留日期、项目／空间二选一和认证模式；Apple 显示 Mac 平台要求，Windows 不出现自动安装承诺。

[Azure 身份深色](../../design/studio-client/assets/provider-cloud-identity-dark.png) · [Watsonx 浅色](../../design/studio-client/assets/provider-watsonx-light.png) · [Apple 中文紧凑窗口](../../design/studio-client/assets/provider-local-compact.png)

截图为隔离验证配置。1440×1024 和 800×600 均保持 700px 弹窗、内容内部滚动；小窗口左右各 50px，无页面横向溢出、scrollY=0。未调用云模型或执行云登录。

### S23：rc2 Skill 与 Context

内置 Skill 使用原资源库视觉，新增启禁图标，与定义编辑权限分开；启禁经服务读回版本 1→2→3，定义保持不变。Context 增加本地输入分项、具名工具和项目简报卡片；长路径逐行换行，实际来源 JSON 保留在展开区。

[内置 Skill](../../design/studio-client/assets/rc2-builtin-skill-dark.png) · [深色输入分项](../../design/studio-client/assets/rc2-context-input-dark.png) · [浅色项目简报](../../design/studio-client/assets/rc2-project-brief-light.png) · [中文紧凑窗口](../../design/studio-client/assets/rc2-context-compact.png)

初次截图发现继承的全局 dl 双列样式导致长路径挤列，修正后最终包中各行在 1440×1024 占满 503px，在 800×600 占满 207px；无横向溢出，根页面 scrollY=0。图中回复来自独立本机协议测试端点，Context 是实际 rc2 调用捕获，不能作为真实模型编码能力得分。

### M02：main 重建后的桌面验证

[最终生产程序](../../design/studio-client/assets/main-build-verification.png) 在 1440×1024 中显示实际流式回复、Markdown 标题、TypeScript 高亮和 CoreService Context 输入分项。8 次界面流式更新通过，根页面 scrollY=0。截图使用独立本机协议测试端点；健康接口实际版本为 0.1.0rc2，正常关闭后 Sidecar 停止。构建和运行详情见 [完整验证报告](../../verification/studio-client/main-build-verification.md)。



<a id="s59-model-picker-qa"></a>

## S59 视觉验收

Source: `StudioClient/docs/design/s59-model-picker-qa.md`.


final result: passed

### 参考与实现

- 来源：用户选择的第1张效果图，[纯文字齐左参考](../../design/studio-client/assets/evidence/s59-model-picker-reference.png)，原图1298×1212。
- 实现：正式App、DockLayout、Composer与MenuSelect组件的隔离数据预览。比较状态为深色英文、deepseek-v4.1-flash选中、High档位、模型菜单展开。
- 比较视口及实际截图：1440×900 CSS px／1440×900像素，devicePixelRatio为1；窄屏截图为560×740 CSS px／560×740像素。参考图在同一画面按337px宽显示，使图中约1012px宽的弹层归一到约263px；真实弹层宽260px。未把整幅图片尺寸误当成弹层尺寸。
- implementation screenshot path：当前任务内嵌CUA截图「完成方案 1 与实际菜单的同屏视觉验收」。浏览器接口提供了实际截图，但此设备不提供截图落盘/页面导出接口；不伪造PNG文件路径。
- 全景与重点区域：参考图与实际模型弹层同屏显示，模型行、分组、选中状态和强度区域均可直接比较；另外捕获560px深色及浅色中文整窗，以检查两侧栏、顶部入口和输入工具栏。

### 必查表面

| 项目 | 结论 |
|---|---|
| 字体与排版 | 保留产品配置的UI字体与12px模型行；名称、默认项和分组齐左，无空图标列。参考图是放大的概念图，未将其放大字号直接用于产品 |
| 间距与布局 | 面板260px，模型文本与分组文本起点一致；输入区保持三行基线，底部工具单行。右栏恢复后实测356px，可正常显示Context卡片 |
| 颜色与状态 | 使用现有深浅主题变量、蓝色选中底色和右侧勾选；无新色系、头像或重复模型图标 |
| 图像及资产 | 此方案只有原生文字、Phosphor功能图标和控件；参考图仅用于验收，未作为不可交互图片替换生产UI |
| 文案与内容 | 保留模型原名、供应商分组、默认模型与强度选择；没有把方案标题或测试说明混入生产界面 |

参考图的High滑块位于约四分之三处，实际分档控件将最高声明档位放在右端，属于正确参数语义。保留用户现有字体、260px面板和40px推理控件尺度属于既有产品约束，不复制图像放大造成的尺寸差异。

### 比较与修复历史

1. 初次窄窗口检查发现[P1]：继续缩小后，重新定位的浮层可见，但按钮仍显示收起。补上真实Dockview样式的回归，先复现失败，再修复新浮层的显隐状态；复查560px和544px时全部右侧工具保持隐藏。
2. 初次恢复宽窗口发现[P2]：右栏被恢复为约142px，Context内容过窄。新增跨越最小宽度的回归，保留最后的可用宽布局并修正恢复尺寸；复查1440px时右栏356px，内容完整。
3. 旧窄屏CSS会隐藏左栏展开入口。覆盖该规则，560px实测左栏可临时打开和关闭，输入区宽486px不变。
4. 最终同屏模型比较、双主题与宽窄状态复查均无待修复P0/P1/P2问题。

### 响应式结果

| 视口宽度 | 左侧栏 | 右侧栏 | 输入工具栏 |
|---:|---|---|---|
| 1440px | 展开 | 展开 | 单行，无裁切 |
| 1050px | 自动收起 | 展开 | 单行，无裁切 |
| 800px | 收起 | 自动收起 | 单行，无裁切 |
| 560px | 收起，可覆盖打开 | 收起，可覆盖打开 | 单行，输入区486px宽 |
| 544px | 收起 | 收起 | 单行，输入区470px宽 |

已操作：左右临时展开/关闭、右侧Context切换、最小宽度往返、草稿保持、模型菜单展开、中文与浅色主题。浏览器应用错误日志为空。使用隔离示例数据，没有调用真实模型或修改用户服务配置。

### 验收清单

- [x] 方案1的纯文字齐左与右侧选中标记。
- [x] 先收左侧，再收右侧全部工具Tab。
- [x] 最窄窗口输入控件不换行、不裁切。
- [x] 临时展开、宽布局恢复及草稿/选中项保持。
- [x] 深浅主题、中英文及错误日志检查。

无阻塞性的后续视觉问题。本报告不宣称真实付费模型调用或原生窗口边框已做额外端到端验证；原生最小尺寸配置通过桌面构建检查。

### 2026-09-21：S60 用户反馈复查

S59验收后用户报告右栏正文残留。本轮正式App复现了标签隐藏但Context正文覆盖输入区的情况；旧检查没有涵盖独立正文覆盖层在延迟渲染帧之后的可见性。两项新增回归明确等待渲染帧并检查正文，修复前均失败。

临时侧栏中的工具内容改在组内渲染，恢复时复用组件并恢复原渲染器；收起正文、重新展开、内部点击及来源展开状态保持均通过。检查器使用右侧分栏图标，布局菜单改为上下分区图标，两者在同一工具栏可辨识。

正式App浏览器预览完成深色英文1280px、浅色中文1440px及双主题560px验证。收起后的截图与用户反馈对应，右侧无残留内容，输入区未被遮挡；放大恢复后Context来源展开状态和草稿仍在。截图作为本任务内联浏览器证据，未宣称另有本地截图文件。浏览器错误日志为空；服务处于未连接状态，无真实模型请求或用户数据操作。临时预览关闭、视口已恢复。

S60结果：passed，无待处理阻塞项。22项定向测试通过。



<a id="menu-icon-audit"></a>

## 菜单交互与图标核对

Source: `StudioClient/docs/menu-icon-audit.md`.


更新日期：2026-09-19，S28–S42，当前 main。范围为客户端自定义弹出菜单和选择菜单，并核对原生表单选择器的图标限制。没有修改 CoreService。

### 两处界面问题

- 面板标题栏右侧 React 宿主原先占满高度，但内部按钮未垂直居中。现在宿主使用 Flex 居中；实际浏览器测量三个面板组，按钮相对标题栏内容区的垂直偏移、图标相对按钮的水平／垂直偏移均为 0px。提示文字移除多余的冒号。
- 通用「更多操作」原先使用独立的绝对定位菜单，缺少外部点击和键盘退出处理。现在复用统一菜单组件，以 Portal 显示，使用相同圆角、颜色、阴影、图标与行间距。点击外部、切换焦点、窗口失焦、外部滚动／窗口缩放均关闭；Esc 关闭并返回触发按钮，方向键和 Enter 可执行操作。菜单内部滚动保持打开。
- 原有操作作用域、最新版本读取和 ETag 逻辑保持不变；打开菜单和关闭菜单均不发起业务请求。

### 图标分配规则

不同固定功能使用不同的完整图形。同一个功能出现在不同入口时保持同一图标；方向箭头、关闭按钮和选中勾选属于通用控件，不为每个实例随机换图标。

操作菜单使用「资源符号＋动作角标」：例如变更提案的列出、创建、查看、审阅、应用和放弃，分别使用不同动作角标。这样保留资源关联，也能区分操作。注册表覆盖全部 154 个 API 操作，其中 152 个允许出现在人工操作菜单；SSE 和授权回调仍不提供人工执行入口。rc.70 的工作区删除与会话删除分别采用文件夹／会话资源符号加删除角标。

校验同时覆盖 14 项固定菜单动作、7 个面板图标和 7 类合并目标，共 182 组固定图形。测试比较实际渲染 SVG，忽略标识属性后没有重复。运行时如果新菜单误传重复图标，会将冲突项的图标留空，不会用相同默认图标填满列表。

| 菜单类别 | 当前图标情况 | 入口 |
|---|---|---|
| 通用「更多操作」 | 150 项可见操作各有独立完整图形 | 状态栏、变更、会话、运行、活动、工作流、设置、工作区、Provider、资源库，共 12 处引用 |
| 面板操作 | 四向停靠、浮动、最大化、还原、关闭均区分；合并目标以目标组首个面板的资源符号＋合并角标区分 | 每个停靠组 |
| 检查器开关 | 右侧分栏轮廓，区分左侧会话栏 | 会话工具栏 |
| 面板布局 | 入口使用上下分区布局；7 个面板使用各自图标，恢复默认使用布局＋恢复角标 | 会话工具栏 |
| 隐藏标签列表 | 沿用各自面板图标，不使用通用标签图标 | 标签溢出按钮 |
| Agent 模式 | Build／Plan 使用不同图标；自定义项目见例外 | 输入区 |
| 模型选择 | 默认模型使用独立图标；动态项目见例外 | 输入区 |
| 运行中消息动作 | Steer／Queue 图标不同 | 输入区 |
| 工作区选择 | 全部工作区使用独立图标；动态条目显示名称／目录，不重复文件夹图标 | 左侧栏 |

### 未展示图标的项目与原因

| 项目 | 原因和处理 | 位置 |
|---|---|---|
| 动态模型条目、失效的当前模型引用 | 服务可返回任意名称，没有可靠的逐模型唯一图标；保留名称和 Provider 分组，图标位留空，不重复 CPU 图标 | ComposerSettings 的 Session model |
| 自定义主 Agent、失效的当前模式 | 名称和职责由用户定义，不能仅凭名称臆造图标；不再全部使用同一个人物图标 | ComposerSettings 的 Agent mode |
| 原生表单 select 的选项 | 当前使用系统原生 option，不支持同一套 SVG 菜单图标；保留系统选择器的文本和键盘行为，下文逐文件列出 | 工作区／资源选择、配置枚举、语言／字体等表单 |
| 动态工作区条目 | 用户任意命名，不能分配稳定且唯一的语义图标；通过目录路径区分，图标位留空 | WorkspacePicker |
| 未注册的新菜单图标或重复配置 | 默认留空；必须补充语义明确且不冲突的分配后才显示 | 共享 MenuSelect 防重复规则 |

当前固定操作菜单没有缺失图标；上述动态项目与原生表单选项是明确保留的例外，没有拿相同默认图标代替。

### 验证

- 操作菜单新增回归先复现外部点击不关闭、被父容器裁切、键盘无法选项三项失败，再修复。原有带版本操作的读回与作用域保护测试通过。
- 定向 31 项菜单／停靠／输入区用例通过；首次新测试误把 listChangeSets 的 copy_id 路径参数写成 workspace_id 查询，按现有契约修正测试后，仅重跑该测试文件 5 项并通过。
- 实际浏览器验证暗色英文、浅色中文、按钮中心、9 个变更操作图标、面板操作及面板布局图标唯一性，外部点击（包含停止事件冒泡的控件）、Esc 焦点返回、方向键／Enter 操作与草稿保留。没有调用真实服务或外部模型。
- 类型检查和 650 项中文文案覆盖检查通过。完整前端套件及安装包结果记录在 [测试记录](implementation.md)。

### 操作图标清单

以下 resource 与 action 对应 `src/features/shared/MenuGlyph.tsx` 的资源／动作符号；逐操作绑定位于 `operation-icons.ts`。隐藏入口仍保留映射用于完整性校验。

| Operation | Resource | Action | Menu |
|---|---|---|---|
| getHealth | health | read | Available |
| getCapabilities | capabilities | read | Available |
| getServiceSettings | serviceSettings | read | Available |
| patchServiceSettings | serviceSettings | edit | Available |
| listWorkspaces | workspaces | list | Available |
| createWorkspace | workspaces | create | Available |
| getWorkspace | workspaces | read | Available |
| patchWorkspace | workspaces | edit | Available |
| getWorkspaceConfiguration | workspaceConfig | read | Available |
| patchWorkspaceConfiguration | workspaceConfig | edit | Available |
| importWorkspace | workspaces | import | Available |
| exportWorkspace | workspaces | export | Available |
| listSessions | sessions | list | Available |
| createSession | sessions | create | Available |
| getSession | sessions | read | Available |
| patchSession | sessions | edit | Available |
| getSessionTree | sessionTree | read | Available |
| previewFork | forks | preview | Available |
| createFork | forks | create | Available |
| listCheckpoints | checkpoints | list | Available |
| listMessages | messages | list | Available |
| getMessage | messages | read | Available |
| searchMessages | messages | search | Available |
| listTurns | turns | list | Available |
| createTurn | turns | create | Available |
| getTurn | turns | read | Available |
| listTurnRuns | runs | list | Available |
| retryTurn | turns | retry | Available |
| getRun | runs | read | Available |
| listAttempts | attempts | list | Available |
| listRunInputs | runInputs | list | Available |
| submitRunInput | runInputs | submit | Available |
| cancelRun | runs | cancel | Available |
| previewResume | checkpoints | preview | Available |
| resumeRun | runs | resume | Available |
| listInvocations | invocations | list | Available |
| getInvocation | invocations | read | Available |
| listRunQuestions | questions | list | Available |
| exportSession | sessionExport | export | Available |
| previewShare | shares | preview | Available |
| createShare | shares | create | Available |
| listRunArtifacts | artifacts | list | Available |
| uploadArtifact | artifacts | upload | Available |
| getArtifact | artifacts | read | Available |
| getArtifactContent | artifacts | content | Available |
| listRunOperations | operations | list | Available |
| getOperation | operations | read | Available |
| resolveOperation | operations | resolve | Available |
| listJobOperations | jobOperations | list | Available |
| listRunProcesses | processes | list | Available |
| getProcess | processes | read | Available |
| stopProcess | processes | stop | Available |
| getRunSnapshot | snapshots | read | Available |
| streamEvents | events | list | Not exposed |
| listApprovals | approvals | list | Available |
| getApproval | approvals | read | Available |
| decideApproval | approvals | decide | Available |
| listGrants | grants | list | Available |
| getGrant | grants | read | Available |
| revokeGrant | grants | revoke | Available |
| getWorkingCopy | workingCopy | read | Available |
| listChangeSets | changeSets | list | Available |
| createChangeSet | changeSets | create | Available |
| getChangeSet | changeSets | read | Available |
| listChangeFiles | changeFiles | list | Available |
| decideChanges | changeSets | decide | Available |
| applyChanges | changeSets | apply | Available |
| createGitOperation | gitOperations | create | Available |
| abandonChangeApply | changeSets | abandon | Available |
| listAgents | agents | list | Available |
| createAgent | agents | create | Available |
| getAgent | agents | read | Available |
| patchAgent | agents | edit | Available |
| deleteAgent | agents | delete | Available |
| listProviderIntegrations | providerIntegrations | list | Available |
| getProviderIntegration | providerIntegrations | read | Available |
| listProviders | providers | list | Available |
| createProvider | providers | create | Available |
| getProvider | providers | read | Available |
| patchProvider | providers | edit | Available |
| deleteProvider | providers | delete | Available |
| listProviderModels | models | list | Available |
| discoverProviderModels | models | discover | Available |
| testProvider | providers | test | Available |
| listSkills | skills | list | Available |
| createSkill | skills | create | Available |
| getSkill | skills | read | Available |
| patchSkill | skills | edit | Available |
| deleteSkill | skills | delete | Available |
| validateSkill | skills | validate | Available |
| planSkillImport | skills | plan | Available |
| listMcpServers | mcpServers | list | Available |
| createMcpServer | mcpServers | create | Available |
| getMcpServer | mcpServers | read | Available |
| patchMcpServer | mcpServers | edit | Available |
| deleteMcpServer | mcpServers | delete | Available |
| listMcpConnections | mcpConnections | list | Available |
| createMcpConnection | mcpConnections | create | Available |
| closeMcpConnection | mcpConnections | close | Available |
| listMcpTools | mcpTools | list | Available |
| patchMcpTool | mcpTools | edit | Available |
| createMcpAuthorization | authorizations | authorize | Available |
| getAuthorization | authorizations | read | Available |
| completeAuthorizationCallback | authorizations | callback | Not exposed |
| listWorkflows | workflows | list | Available |
| createWorkflow | workflows | create | Available |
| getWorkflow | workflows | read | Available |
| patchWorkflow | workflows | edit | Available |
| deleteWorkflow | workflows | delete | Available |
| listWorkflowVersions | workflowVersions | list | Available |
| createWorkflowVersion | workflowVersions | create | Available |
| getWorkflowVersion | workflowVersions | read | Available |
| validateWorkflow | workflows | validate | Available |
| convertWorkflow | workflows | convert | Available |
| runWorkflow | workflows | run | Available |
| listMemories | memories | list | Available |
| createMemory | memories | create | Available |
| getMemory | memories | read | Available |
| patchMemory | memories | edit | Available |
| deleteMemory | memories | delete | Available |
| searchMemories | memories | search | Available |
| listMemoryIndexJobs | memoryIndex | list | Available |
| rebuildMemoryIndex | memoryIndex | rebuild | Available |
| cancelMemoryIndexJob | memoryIndex | cancel | Available |
| listMemoryJobs | memoryJobs | list | Available |
| createCredential | credentials | create | Available |
| getCredential | credentials | read | Available |
| deleteCredential | credentials | delete | Available |
| listPlugins | plugins | list | Available |
| getPlugin | plugins | read | Available |
| patchPlugin | plugins | edit | Available |
| deletePlugin | plugins | delete | Available |
| planPluginImport | plugins | plan | Available |
| getInstallationPlan | installationPlans | read | Available |
| executeInstallationPlan | installationPlans | run | Available |
| getDebugState | debugState | read | Available |
| getBreakpoints | breakpoints | read | Available |
| setBreakpoints | breakpoints | edit | Available |
| stepWorkflow | workflows | step | Available |
| updateDebugState | debugState | edit | Available |
| getSessionContext | sessionContext | read | Available |
| getInvocationContext | invocationContext | read | Available |
| compressContext | sessionContext | compress | Available |
| clearContext | sessionContext | clear | Available |
| listCommands | commands | list | Available |
| executeCommand | commands | run | Available |
| getCatalog | catalog | read | Available |
| getJob | jobs | read | Available |
| resumeJob | jobs | resume | Available |

S32 已将 App 侧栏工作区筛选移至自定义菜单，以下原生选择器清单同步移除该项。

### Native form selectors

| Source | Select controls |
|---|---:|
| `src/AppearanceSettings.tsx` | 4 |
| `src/features/activity/ActivityLists.tsx` | 1 |
| `src/features/changes/ChangesPanel.tsx` | 1 |
| `src/features/providers/FallbackEditor.tsx` | 1 |
| `src/features/providers/ProviderAuthentication.tsx` | 1 |
| `src/features/providers/ProviderConnection.tsx` | 1 |
| `src/features/providers/ProviderCreateFields.tsx` | 4 |
| `src/features/providers/ProviderTargetFields.tsx` | 1 |
| `src/features/providers/ReasoningFields.tsx` | 1 |
| `src/features/settings/MemorySettings.tsx` | 2 |
| `src/features/settings/ModelAssignments.tsx` | 1 |
| `src/features/settings/WorkspaceSettings.tsx` | 1 |
| `src/features/shared/ConnectionDialog.tsx` | 1 |
| `src/features/shared/SchemaFields.tsx` | 3 |
| `src/features/shared/SessionFields.tsx` | 2 |
| `src/features/workflows/WorkflowPage.tsx` | 2 |

S37：新增 getSessionTitleJob 使用 TextAa 文字标题符号＋读取角标，与会话、消息及通用 Job 图标区分，固定菜单图形查重继续通过。



<a id="settings-ui-audit"></a>

## S67 设置页检查与修正

Source: `StudioClient/docs/settings-ui-audit.md`.


2026-09-23。按实际任务检查常规、工作区、服务商与模型、模型用途、记忆、权限、执行、保留策略、数据与恢复共九页，并检查服务商连接子页。沿用现有主题、字体、图标和前后端边界，未修改用户服务配置。

### 逐页结果

| 步骤 | 页面 | 原问题与修正 | 当前状态 | 本机截图 |
|---|---|---|---|---|
| 1 | 常规 | 保留字体/主题即时保存；隐藏无关的服务保存按钮，连接管理入口显示文字。 | 通过 | [原页面](../../../../.dev/studio-client/screenshots/imported/s67-audit/01-general-before.png)／[修正后](../../../../.dev/studio-client/screenshots/imported/s67-audit/01-general-after.png) |
| 2 | Workspace | 原始 JSON 占据主体、操作图标散落、原生选择框不统一。改为项目身份、默认行为、上下文与记忆概览；来源与完整配置折叠，加载/失败/空状态明确。 | 通过 | [原页面](../../../../.dev/studio-client/screenshots/imported/s67-audit/02-workspace-before.png)／[修正后](../../../../.dev/studio-client/screenshots/imported/s67-audit/02-workspace-after.png)／[等宽菜单](../../../../.dev/studio-client/screenshots/imported/s67-audit/02b-workspace-menu-after.png) |
| 3 | 服务商与模型 | 连接地址和 SDK 内部参数混杂，操作只显示图标，模型内部引用显眼。改为连接/认证分区，高级接入折叠、常用操作显示文字；六类表单选择器统一。 | 通过 | [原列表](../../../../.dev/studio-client/screenshots/imported/s67-audit/03-providers-before.png)／[新列表](../../../../.dev/studio-client/screenshots/imported/s67-audit/03-providers-after.png)／[原连接表单](../../../../.dev/studio-client/screenshots/imported/s67-audit/03b-provider-connection-before.png)／[新连接表单](../../../../.dev/studio-client/screenshots/imported/s67-audit/03b-provider-connection-after.png) |
| 4 | 模型用途 | 只有三个选择框，用途和默认值含义不清。按对话、意图、摘要分区，说明模型继承，失效引用仍保留并标识。 | 通过 | [原页面](../../../../.dev/studio-client/screenshots/imported/s67-audit/04-model-assignments-before.png)／[修正后](../../../../.dev/studio-client/screenshots/imported/s67-audit/04-model-assignments-after.png) |
| 5 | 记忆 | 提取、检索和数值调优混在一起。拆分用途区域，低频数量设置放入高级检索，管理/重建/任务记录入口显示文字。 | 通过 | [原页面](../../../../.dev/studio-client/screenshots/imported/s67-audit/05-memory-before.png)／[修正后](../../../../.dev/studio-client/screenshots/imported/s67-audit/05-memory-after.png) |
| 6 | 权限 | 旧服务默认值看起来像当前会话权限。优先解释会话入口与三种权限，将旧配置兼容参数折叠。工具列表明确区分无限制与空列表禁止全部。 | 通过 | [原页面](../../../../.dev/studio-client/screenshots/imported/s67-audit/06-permissions-before.png)／[修正后](../../../../.dev/studio-client/screenshots/imported/s67-audit/06-permissions-after.png) |
| 7 | 执行 | 长表单直接暴露字段名、重复“保持不变”，开关也是原生选择框。按执行、规划验证、上下文、搜索、快照组织，开关、单位和简短说明替代机械参数展示。 | 通过 | [原页面](../../../../.dev/studio-client/screenshots/imported/s67-audit/07-execution-before.png)／[修正后](../../../../.dev/studio-client/screenshots/imported/s67-audit/07-execution-after.png) |
| 8 | 保留策略 | 历史、备份、分支临时数据混排，时间单位不直观。分为历史备份与分支预览，分钟展示有效期，低频容量参数折叠。 | 通过 | [原页面](../../../../.dev/studio-client/screenshots/imported/s67-audit/08-retention-before.png)／[修正后](../../../../.dev/studio-client/screenshots/imported/s67-audit/08-retention-after.png) |
| 9 | 数据与恢复 | 字节整数和安装参数占满页面。优先显示导出大小/有效期，使用 MiB/分钟；分享和安装调优折叠，恢复说明与完整配置入口独立。 | 通过 | [原页面](../../../../.dev/studio-client/screenshots/imported/s67-audit/09-data-before.png)／[修正后](../../../../.dev/studio-client/screenshots/imported/s67-audit/09-data-after.png) |

上述截图由本轮 Computer Use 捕获并核对，保存在忽略目录 `.dev/studio-client/screenshots/imported/s67-audit/`（仓库根目录），用于本机检查，不随源码提交。页面展开区域通过原生截图直接核对；表中截图覆盖主要内容，不表示所有高级字段同时显示在一张图内。

### 一致性和可访问性

- 设置选择器统一使用共享 Portal 菜单，宽度跟随触发框；保留搜索、键盘选择、Escape 和焦点恢复。
- 操作按钮保留文本；高级区域具有展开状态；输入框有名称，布尔项使用开关语义。长路径/引用可换行，内容区域按宽度改为单列。
- 560×850 中文浅色隔离预览检查 Workspace、执行、服务商列表与连接表单。页面宽度均未超过560px；工作区触发框479px，连接协议触发框和弹层均441px，协议弹层位于x=56–497。修复设置标签栏滚动条覆盖和英文漏项。
- 窄屏预览使用显式虚构本地状态，与实际 CoreService 断开，临时源码及浏览器标签已清理、视口已恢复。热更新过程出现过夹具重复挂载提示，完整重新加载后的控制台没有错误或警告。未通过截图宣称完整读屏器或 WCAG 合规。

### 数据与验证

工作区、模型、记忆和设置组分别先补失败复现。最终前端完整套件执行一次：75个测试文件、481项用例通过；类型检查与806项静态中文文案检查通过。后续仅微调样式和补充动态文案，没有重复全量测试。

保存仍走已有 Rust Channel 与公开接口。工作区资源/配置分别使用自己的版本，服务配置保留 ETag；更新局部字段不会覆盖其他组。MiB/分钟/百分比转换回原契约单位，压缩比例开区间仍由公共校验约束；`allowed_tools=null` 和 `[]` 的含义分别保留。辅助模型未选时继承对话模型，默认对话模型为空不会自动选择一个服务商。

本轮没有修改 CoreService、公共接口、权限策略或默认限制，也没有提交真实凭据、重建索引、调用模型、安装 SDK 或恢复数据库。真实配置写入行为由组件/桥接请求测试验证；本机 UI 只进行查看、导航和展开操作。

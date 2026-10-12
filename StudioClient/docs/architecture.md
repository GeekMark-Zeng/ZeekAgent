# StudioClient 架构设计

## 1. 目标与已确认边界

客户端完整承接 CoreService 当前公开能力，复用已确认 Demo 的组件形状、布局、主题变量、字体设置、Markdown 与图标交互。数据、状态和操作改为真实服务契约。不会创建演示任务、伪造完成状态或在服务不可用时退回模拟数据。

Tauri 主进程负责 HTTP、SSE、二进制传输、连接设置和系统文件对话框。React 仅负责展示、交互草稿和服务数据投影。CoreService 持有任务、工作副本、凭据、执行权限、工作流、检查点和数据库；客户端不复制这些执行职责。

## 2. 进程与数据流

```mermaid
flowchart LR
  UI[React 页面与交互] -->|invoke 提交请求及 Channel| IPC[Tauri 命令入口]
  IPC --> HTTP[Rust 契约路由与 HTTP 客户端]
  HTTP --> CORE[CoreService REST / SSE]
  CORE --> HTTP
  HTTP -->|Channel 响应、错误、事件、传输进度| STORE[前端资源缓存与事件投影]
  STORE --> UI
  IPC --> OWNER[Rust Sidecar 生命周期]
  OWNER --> LAUNCH[随包提供的原生启动器]
  LAUNCH --> CORE
```

命令返回值仅表示命令调度／校验是否成功。业务响应、HTTP 错误、SSE 信封和文件传输结果都经 Channel 交付；不使用全局 Tauri Event 承载业务数据。普通请求有独立 request_id，流有独立 subscription_id，可取消客户端订阅但不隐式取消 CoreService Run。

## 3. 模块

完整目录与文件归属见[项目结构](../../docs/project-structure.md)；临时开发输出统一使用根目录 `.dev/studio-client/`，不进入源码、测试或正式文档目录。

窗口装饰由 React 顶部导航承载，Tauri 主窗口设置 `decorations: false` 并保留原生阴影／缩放。`WindowControls` 仅调用主窗口的最小化、最大化及正常关闭 API，监听原生尺寸变化同步还原图标；拖动区域由 Tauri 的 `data-tauri-drag-region` 处理，交互控件显式排除拖动。能力文件只新增这些窗口操作权限，CoreService 的 Rust／Channel 数据路径不变。

默认配置为内置服务：Tauri setup 在后台启动 Sidecar，前端连接请求等待同一个启动结果。子进程先绑定 `127.0.0.1:0` 并完成 CoreService lifespan，再通过 stdout 返回含随机启动身份的就绪消息。地址不能指向其他服务，也不需要固定端口探测。启动超时为 60 秒，退出信号可取消等待。

Sidecar 由 Tauri `externalBin` 分发原生启动器，由 `resources` 分发完整 Python 3.12.14 运行时和按 CoreService 锁文件安装的 wheel／依赖。保留真正的 `sys.executable`、venv、包元数据和 vendor ripgrep，保证原生命令与插件环境逻辑能够工作。Python 封装只管理启动、就绪和退出，不替代 CoreService 业务实现。

父进程控制管道在服务入口复制为不可继承的独立描述符，普通 stdin 重定向到空设备。CoreService 创建的 Git／工具子进程不会读到这条控制管道，也不会因共享控制输入阻塞。

关闭客户端时先请求优雅退出；stdin EOF 也触发退出，超时清理拥有的进程。Windows 启动器在创建 Python 子进程前加入 kill-on-close Job Object，覆盖它拥有的后代。外部连接模式不启动、不认领外部进程；从内置切到外部时保留已启动的内置服务到客户端退出。

内置正式数据使用应用本地数据目录的 `core`，开发数据使用 `core-dev`，不会自动迁移外部服务的 `~/.zeek`。连接设置持久化模式及外部地址；内置 Job 记录使用数据目录身份，避免随机端口变化丢失记录。完整运行说明见 [运行与调试指南](run-and-debug.md)。

| 层 | 职责 |
|---|---|
| `scripts/` | 从本仓库 OpenAPI 生成操作目录、模型、Schema 及覆盖文档；检查契约漂移 |
| `src/contracts/` | 可追溯到 OpenAPI 的类型和校验数据 |
| `src/bridge/` | 唯一 IPC 入口、Channel 生命周期、响应分发、错误与传输状态 |
| `src/state/` | 资源缓存、列表分页、选择、SSE 去重、快照和执行状态投影 |
| `src/features/` | 会话、变更、上下文、资源、设置、工作流、活动及恢复 |
| `src/styles/` | 延续 Demo 的视觉变量与组件布局 |
| `src-tauri/src/transport/` | Reqwest HTTP、SSE 解码、重连及文件内容接收 |
| `src-tauri/src/commands/` | Tauri Channel 命令、系统文件选择、连接配置 |
| `src-tauri/src/bridge.rs`、`src-tauri/src/sidecar/` | 就绪前请求隔离、服务模式、启动身份、退出和日志 |
| `sidecar/` | 随包启动器、服务控制入口与运行时完整性测试 |

每个源文件少于 1,500 行。生成结果按模型及业务组分片，避免不可审阅的超大文件。

## 4. 请求契约

Rust 只接受生成目录中的 operation_id；前端不提交任意 URL。路径参数逐段编码，查询参数按契约构造。连接地址仅允许回环；关闭 HTTP 代理与重定向，避免本机服务请求被转发至第三方。

写操作携带服务要求的 Idempotency-Key 与 If-Match。每次明确的新操作创建新幂等键；不确定结果的重试复用原请求语义及原键。客户端不对写请求进行自动重发，不在 412 后用新版本静默覆盖。

响应保留 HTTP 状态、ETag、Location、Retry-After、X-Request-ID、下载元数据及结构化错误。204 与 JSON null 分开处理；下载和上传不走字符串伪装。分页保留 next_cursor 和 snapshot_cursor，后续页不改变筛选条件。

## 5. 事件与恢复

Rust 按 SSE 帧边界解码多行 data、UTF-8 分片、CRLF、注释和心跳。SSE 的 id 是签名恢复游标，不能用 event_id 替代。前端按 event_id／sequence 去重；消息按 message_id、attempt_id、block_id、delta_index 投影，工具参数支持 arguments_reset。不同尝试的内容不能拼成一个成功回答。

Run 订阅使用冻结业务快照及其分页后，从 snapshot_cursor 继续；服务级流先建立再加载资源。断线重连使用最后已处理游标。410 触发快照重建，不静默跳到最新状态。待审批、持久问题、unknown 操作与后台清理状态必须恢复到 UI。

历史消息和当前输入属于服务，界面语言切换不翻译它们。reasoning 仅在轨迹中显示服务实际公开内容，主会话不展示思考正文；规范投影保留内容而不另存一份轨迹。Markdown 增量即时渲染，停止／失败时保留原有部分输出。使用量区分实际、估算和未知。会话分组和轨迹的数据边界见[S98说明](conversation-trace.md)。

## 6. 交互与业务约束

桌面外壳由 viewport.css 限定在可见窗口内：body 固定、html／root／app 按视口分配高度，Grid 行允许收缩。根页面和主框架不承担滚动；消息、上下文、设置、资源列表、输出及弹窗正文各自滚动，抵达边界后不把滚动传给外壳。菜单／提示的 Portal 和窗口按钮保留原有层级。

- 模式和默认模型变更只影响下一轮；活动 Run 使用冻结配置。
- `ComposerSettings` 将模式／模型选择放入发送区，按会话的 workspace_id 查询 Provider 和主 Agent；使用最新缓存版本调用 `patchSession`，成功后同步会话缓存，保存期间阻止发送。连接或会话变化后丢弃迟到的结果。
- `MenuSelect` 为模式、模型、引导／排队、面板菜单及通用操作提供统一圆角菜单，通过 Portal 避免输入区裁剪，优先贴近按钮向上展开并限制在视口内；选择菜单使用 listbox／option，操作菜单使用 menu／menuitem。支持搜索、分组、焦点恢复、键盘导航和 IME 输入保护，捕获外部指针事件并在窗口失焦时关闭。显示内容沿用双主题与语言设置，模型／服务商名称保持原文。
- 忙碌时 queue 创建后续 Turn，steer 提交当前 Run 输入；accepted 与 applied 分开显示。
- 批准需要当前版本及 action_digest；变更命令后重新提交审批决定；不自动扩大授权。
- unknown 操作先核对证据，后显式恢复；取消订阅不是取消任务。退出桌面会停止其拥有的内置服务，未完成任务按 CoreService 中断／恢复语义处理，外部服务不受影响。
- 接受变更、应用变更、Git 提交和推送分别操作；预览绑定 digest 和版本。
- 分叉预览、历史重放预检、分享预览和安装计划需要用户审核服务生成的具体结果后继续。
- 模型配置采用共享上下文窗口与输出上限，思考强度及可选档位按模型保存；用户编辑旧模型时只转换该模型的草稿。通用模型表单与专用编辑器复用同一字段组件及语义校验，禁止同时提交新旧容量字段；观察上下文单独显示输出预留和实际请求强度。
- Provider 连接与独立模型在 Settings；用途分配和 Memory 单独列出。创建服务商使用专用认证表单：`createCredential` 成功后把 ID 放入 `ProviderDefinition.credential_ref`，再调用 `createProvider`，两个请求均沿用 Rust／Channel 桥接。
- `BuiltinProviders` 从实时接入目录读取状态、协议和建议地址；`builtin-presets` 保存经官方资料核对的可编辑声明。快速接入在保存前再读取具体目录项，拒绝 pending／不匹配协议；新增字段保留原有自定义配置与冻结语义。
- SDK 本机安装通过 `provider_runtime` Tauri 命令调用；Rust 绑定当前内置服务数据目录并持有取消令牌，原启动器复用进程树拥有关系。前端与 Rust 使用同源生成的目录／锁元数据（70 种 SDK，69 种 Windows x64），拒绝平台不匹配。随包 Python 入口复用 CoreService 的 1.0／1.1 锁校验和不可变安装实现，结果及 source_builds 通过 Channel 返回；不新增 HTTP API，外部服务不使用内置安装路径。
- 云身份与部署目标属于 ProviderDefinition，随已有条件更新提交。9 种身份按接入及模式限制字段；无密钥模式清除互斥 credential_ref，密钥模式通过已有 Credential API 加密。AzureChatOpenAI 的身份 SDK 独立写入 cloud_identity.sdk_runtime_ref。安装前仅在校验副本使用占位引用，只有 Rust 返回的真实引用才会持久化。CLI／profile 路径属于服务主机，不由 React 读取文件或解析身份。
- 认证支持密码输入、环境引用、已有引用与无认证。密码独立于 Provider 草稿和 JSON 编辑区，仅保留于当前输入状态；凭据成功后清空，错误提示不回显输入值。凭据和服务商不属于一个后端事务：局部成功显示保存的引用，重试保留同一请求语义的幂等键，服务商失败不盲目撤销可能已被引用的凭据；连接切换会中止后续写入。
- 工作区入口共用 Rust 原生目录选择与 Channel 回传。注册前读取全部分页以复用已有目录，创建冲突时只在找到同一目录后复用；请求失败仍显示真实错误。选择期间若切换连接或卸载入口，迟到结果不触发新连接的注册或选择。
- 新建会话使用专用表单，完整保留 SessionCreate 的工作区、标题、Agent、模型和执行模式；省略默认 Agent／模型，让服务执行配置继承。成功后同步工作区筛选和会话选择。
- 工作流采用真实五类 V1 节点、固定版本、调试状态和权限上限；V2 代码节点不会伪装为可运行。
- 低频与复杂配置提供有 Schema 约束的编辑入口，保留所有服务字段，不能用不完整表单覆盖未编辑字段。

## 7. 本地数据与安全

客户端只保存语言、主题、字体、布局、服务连接地址和必要的恢复信息；不保存 Provider 明文密钥。凭据创建直接经 Rust 传给服务，展示元数据；错误记录不包含请求中的敏感正文。上传由 Rust 读取用户所选文件，下载由 Rust 写入用户确认的位置。外部 OAuth URL 仅允许 http/https 并显式打开系统浏览器。

工作流草稿连同编辑时的源版本保留在本机，避免切换页面丢失未保存内容；提交仍使用原版本作为前置条件。Job 注册按服务地址隔离，最多保留最近 200 个已观察 ID；更换服务会清理当前会话选择，旧连接迟到的写响应不会写入新服务视图。

生产 CSP 允许本地资源与 Tauri IPC，不给前端 CoreService HTTP 或任意网络权限。开发 WebSocket 仅用于 Vite 热更新。正式程序没有浏览器直连降级和模拟传输。

请求 Schema 校验在构建前生成静态 JavaScript，避免 Ajv 运行时编译需要 `unsafe-eval`。生成脚本仅带入请求实际依赖的 Schema，并将运行库转换为静态 ESM 导入。服务仍负责全部权威语义校验。

前端操作目录省略未被界面使用的完整响应示例，响应结构仍由生成的 TypeScript 模型表达。验证器按功能分包，工作流引擎按需加载；生产包不依赖 CDN 字体或远程脚本。

## 8. 验证与交付

先验证 Rust 路由、错误、SSE、取消、上传／下载，再验证前端 Channel 契约、事件投影和具体业务交互。使用独立 CoreService 数据目录进行联调，避免修改用户现有资料。外部 Provider、MCP、OAuth、容器和其他 OS 的验收分别记录，不把模拟服务器测试写成真实外部服务通过。

保持 Demo 直至正式客户端替代完成；保存必要视觉证据后删除 Demo 工程和其本地服务。每完成一部分，更新任务与实施记录并自动提交。

## 9. 依据

- [CoreService 文档](../../CoreService/docs/README.md)、本仓库 OpenAPI 与实际 API 实现。
- [Tauri Channel](https://v2.tauri.app/develop/calling-frontend/#channels)：有序流式数据通道。
- [Tauri 命令](https://v2.tauri.app/develop/calling-rust/) 与 [Reqwest](https://docs.rs/reqwest/latest/reqwest/) 官方文档。

## 10. 可停靠面板宿主

S19 使用 `features/docking` 将会话内容与六个工具面板统一为 Dockview 布局。面板ID只用于UI布局；业务状态通过React Context进入面板，`SessionConversation`持有运行订阅、消息投影和调用入口。S98使用`RunTracePanel`替代原输出面板，`RunAuxiliaryPanel`保留进程停止及检查点恢复的版本／代次校验，不保留旧输出标识转换分支。

面板使用 `always` 渲染模式，调整布局时保留 React 实例和滚动容器；恢复默认布局通过 `reuseExistingPanels` 复用内容。布局版本 1 自动保存到本地存储，读取时限制为已知面板／组件，丢弃面板参数并拒绝外部弹出窗口；恢复失败回到默认布局。布局不写入 CoreService，不改变 Rust Channel 传输边界。

布局事件负责持久化，卸载时只释放监听，不能在 DOM 已移除后重新测量浮动窗口并保存零尺寸。普通鼠标浮动标题条拖动暂时让出停靠识别，以避免快速位移与窗口移动手势竞争；松开、取消或失焦后恢复。细节见 [面板布局](panel-layout.md)。

## 11. 工作流画布运行时状态

工作流文档继续保存节点类型、绑定、连线与 `display.studio.nodes` 坐标。`WorkflowCanvas` 单独持有 React Flow 节点的测量尺寸和拖动状态，通过 `applyNodeChanges` 应用画布事件；文档或版本变更按节点 ID 更新语义字段和位置，保留已存在节点的运行时尺寸。新增节点正常测量，移除节点从画布及文档中移除。

不能在每次拖动时丢弃测量尺寸，否则节点及其连线会被隐藏直到重新测量。运行状态、断点与选中样式只做展示叠加，不进入服务文档，也不触发保存操作。参考：[React Flow applyNodeChanges](https://reactflow.dev/api-reference/utils/apply-node-changes)。

## 12. rc2 Context 与内置 Skill

`ContextDiagnostics` 只投影 getSessionContext／getInvocationContext 返回的开放诊断对象，不访问工作区文件，也不自行估算账单。context_token_estimate 的消息分项与工具参数观察分别显示，旧字段缺失保持未知；project_brief 只展示实际捕获快照及来源，project_brief_omitted 不产生虚构环境信息。原始诊断仍可完整展开，主／子调用共用组件。

`SkillStateControl` 将启禁与定义写权限分开。请求通过现有 Rust Channel，先读取资源版本，再以 If-Match 仅提交 enabled；不自动重试冲突，连接变化或卸载后不发送迟到更新。只读 Skill 的通用 patch 表单移除并锁定 definition，删除入口不可用，同名覆盖仍按用户／当前工作区创建。目录按 ID 和 source.writable 工作，不依赖内置 Skill 数量或排列顺序。

Sidecar 打入 0.1.0rc2 的七角色规范及 Skill Markdown；资源完整性测试核对包版本、五项正文哈希及七角色版本标记。内部运行版本 34 由服务处理，客户端不把新提示或 Skill 强加到旧运行；降级见运行文档。

## 13. 构建副本与生成文档

Tauri 的资源复制不清除旧目标文件。build.rs 在复制前通过 build-support/runtime_resources.rs 清理当前 Cargo profile 的 core-runtime；从规范 OUT_DIR 推导唯一目标，校验目录和实际路径，不跟随链接。未启用 desktop feature 的纯 Rust 传输测试不执行此步骤。资源源目录、不可变 SDK 数据和用户 profile 均不在清理范围内。运行时验证支持 STUDIO_TEST_RUNTIME_DIR，可直接检查 release 副本，防止只验证源目录而遗漏最终产物。

文档索引的 SHA-256 使用 LF 标准化文本，消除 checkout 行尾差异；正文变更仍判为漂移。OpenAPI 原始摘要与请求校验规则不因此放宽。

## 14. 菜单图标注册与例外

`MenuGlyph` 提供普通图标及资源／动作组合图标，`operation-icons.ts` 对全部 OperationId 作穷尽映射，`menu-control-icons.ts` 维护固定菜单动作与合并目标。操作注册表完整性与实际渲染图形唯一性由测试验证；相同功能跨入口使用同一个图标。

共享菜单不再把触发器图标当作所有条目的默认图标。未注册动态条目和重复配置留空；不为任意模型／Agent 名称猜测或随机分配图标。例外与原生表单选择器清单见 [菜单图标核对](menu-icon-audit.md)。业务调用继续由 OperationMenu 的原有作用域和版本读取路径进入 ActionDialog；视觉改动不改变 Rust Channel 边界。


## 工作流节点身份与编辑状态（S31）

Node ID 的改名由纯函数 `features/workflows/rename-node.ts` 处理，以新 WorkflowDocument 原子替换草稿。只更新契约定义的节点引用和 `display.studio.nodes` 键；Binding 的 `from` 使用 JSON Pointer token 转义，`value` 常量、提示词、Schema 和外部资源引用不遍历替换。约束依据 CoreService 的工作流结构与绑定校验，服务端代码未修改。NodeIdentity 负责输入、错误、取消和待应用有效性，运行时冻结的版本与调试检查点不重命名。

ResizableInspector 把栏宽作为客户端外观状态存入 `zeek-studio-workflow-inspector-width`，不写入服务文档。Pointer Capture 保持拖动，ResizeObserver 根据容器宽度收紧上限；释放指针后持久化，取消拖动恢复偏好。节点属性查询校验仍通过原来的 aside 引用执行。

HighlightedTextarea 是共用 JSON 表单的展示适配：原生 textarea 负责所有输入和焦点，aria-hidden 的高亮层只展示 highlight.js 转义后的标记，滚动位置同步。SchemaFields 保留 JSON draft、最后成功提交值与自定义有效性；高亮不参与数据序列化或 CoreService 请求。未引入新的编辑器依赖。

## 空白对话与首条消息（S34–S37，当前 rc.69）

App 的新建入口只清空 selectedSessionId、生成草稿标识并打开对话页。空白页始终呈现 Composer，不以列表首项替代草稿。工作区、执行方式、Agent 与模型先在本地编辑，未指定 mode 时省略字段，让服务解析默认 Agent。

首次发送现在只调用 createSessionFromMessage，完整 UserInput 一并提交，不传 title，也不再随后调用 createTurn。服务返回 SessionStarted：从 session 读取 ID／标题／版本，从 run.run_id 启动现有快照与 SSE 流；后续消息继续 createTurn。Session 的 ETag 与 Run 的版本分开使用。主输入框和高级表单共用 DraftSessionCreation，将一次逻辑创建的完整正文与 requestId 固定，失败重试保持相同输入；成功接受后清除草稿。旧的首行标题算法及 SessionCreate 公共类型已删除。

CoreApi.acceptSessionStart 保存原接受回执并登记 title_job_id，但不会用旧版本 session 覆盖更新的缓存。接受／幂等重放后额外 GET 当前 Session，避免临时标题覆盖正式或手动标题。ConversationPage 保留草稿转换时的组件身份，直接使用返回首轮 ID，不等待标题任务完成。

Rust CoreClient 保留 createSessionFromMessage 的 90 秒读取／总上限，rc.69 正常接受不会等待标题调用。常规请求和 SSE 保持原有 Client 与超时；两者共用端点校验、禁止重定向、回环解析、错误解码和取消语义。Tauri Channel 传输边界不变，React 不直接调用服务。

附件可在会话创建前上传且不带 session_id。创建请求携带 artifact ID、图片 detail 和 mentioned_agents；服务负责标题模型能力、配置一致性及业务事务。空白页不为 `/plan` 等会话命令创建新运行；不需要会话的目录／帮助命令仍走 executeCommand。已发起的创建完成时不抢占用户新打开的页面。

标题生成与输入裁剪、结构化输出及计费边界由服务控制，见 [首条消息契约](../../CoreService/docs/implementation/session-start.md)。rc.69 接受请求只保存首轮与标题 Job，幂等重放不重复派发首轮；后台任务中断恢复时仍不保证远端模型恰好调用一次。

## 工作副本准备状态（S36）

工作副本 Job 的 job.status 事件含 session_id／job_id，但没有 run_id；仅依赖按 Run 过滤的 SSE 无法得知准备失败。ConversationPage 使用独立 getWorkingCopy 查询，在 preparing 时每 1.2 秒强制刷新，终态、断连或卸载即清理定时器。读取仍通过 Rust／Tauri Channel，不新增浏览器 HTTP。ChangesPanel 共享缓存，只在 ready 时读取变更列表并显示捕获入口。

WorkingCopyNotice 在对话和变更区域共享状态呈现及 Job 定位。JobMonitor 支持 failed／recovery_required 的显式恢复，只有 Operation 全为 succeeded／not_started 才放行；服务继续完成最终版本和副作用核验。工作副本／分叉 Job 状态变化会刷新 getWorkingCopy，恢复后的准备和后续 Run 使用原流程。此层不自动更换工作区路径、修改目录身份或构造成功状态。

## 异步标题观察（S37）

useSessionTitleJob 在 ConversationPage 观察 getSessionTitleJob，与 Run 的生命周期和 Context 标签是否显示无关。queued／running／waiting_approval 每 1.5 秒读取；终态、断连或离开会话页清理定时器。再次打开或重连时刷新已缓存任务，能发现其他客户端恢复后的结果。历史 404 表示无标题 Job，停止观察，不显示错误或反复轮询。

ClientProvider 原有服务级 SSE 在 run.finished 后继续存在，job.status／configuration.changed 会刷新已观察的会话与列表，标题变化不依赖 Run 订阅是否结束。标题 Job 成功时还会主动 GET Session 并刷新 listSessions，覆盖晚订阅／丢失创建回执的情况。绝不将 Job.result.title 直接 PATCH 或写入 Session：applied=false 时以实际 Session 为准，尊重服务端的手动改名保护。

SessionTitleUsage 读取 Job.result.usage，保持独立账单与未知值；旧 rc.68 接受回执没有 title_job_id 时保留其同步 title_usage。新的 getSessionTitleJob 在更多操作中有独立图标，并进入原有 JobMonitor，复用诊断、版本绑定和显式恢复流程。所有新读取仍由 Rust／Tauri Channel 处理。

## 创建失败的编辑锁（S38）

DraftSessionCreation 的请求快照只在结果不确定时保留。明确 4xx 校验／权限／资源拒绝，以及 dependency_unavailable 503 且 Rust 透传的 details.service.configuration_required=model_ref，表示本次创建未被接受，清除快照并让 Composer／ActionDialog 恢复编辑。判断不依赖本地化错误文字。

网络中断、普通 5xx、408、idempotency_conflict 和 operation_result_unknown 继续保留原键／正文；不以更换键的方式掩盖未知结果。解除编辑锁不会清除消息或附件；重新发送使用修改后的参数和新请求身份。Toast 只呈现状态，pointer-events:none 保证不成为输入遮罩。

## 侧栏生命周期（S39）

SessionNavigation 独立管理筛选、归档分类与行操作。单条归档／恢复通过 Rust 传输执行 getSession → 带 If-Match 的 patchSession，仅提交 archived；成功后移除当前快照中的对应条目并保留分页游标，重新进入分类或切换工作区会刷新列表。错误不触发本地假成功，切换连接后丢弃旧操作反馈。通知容器继续穿透指针，仅关闭按钮允许交互。

新增 inspect_workspace_directories 原生命令：React 传入从服务 Workspace 读取的根路径，Rust 仅读取文件系统元数据，经既有 Tauri Channel 返回 available／missing／inaccessible／unknown。每批最多 200 项、并发 8 项，每项两秒超时，连接切换与卸载可取消。相对路径、读取失败和权限不足不会标成 missing，不读取项目文件内容、不创建目录。前端按连接和目录集合隔离结果，监听焦点／可见性变化及菜单打开，丢弃旧检查的迟到结果。

缺失项在工作区选择菜单底部分隔、禁用；选中的失效工作区另有状态提示。此原生检查不是服务端目录身份验证，也不能保证工作副本准备成功。rc.69 时删除接口尚不可用；rc.70 的正式接入见下节，客户端仍不直接修改服务数据库或项目目录。

## rc.70 资源生命周期（S40、S42）

- WorkspaceManager 通过 listWorkspaces 的 archived／deleted 过滤，以及 listSessions(deleted=true) 提供维护视图。归档读取当前 Workspace 再使用 If-Match，仅提交 archived；Composer 阻止归档后的新任务，仍允许引导已经接受的活动运行。删除记录只有查看／清理入口，不能通过 PATCH 恢复。
- ActionDialog 对两个 DELETE 使用专用 ResourceDeleteDialog，所有入口共享范围确认、最新元数据与版本绑定。普通 GET 无法读取已删除 Session 时，从维护列表找回其最新版本；已有 deletion_job_id 直接交给 JobMonitor。两个 DELETE 无请求正文，Rust 使用稳定 requestId 提供 Idempotency-Key。
- 一个删除尝试冻结路径、ETag 和请求标识；不确定响应保留原尝试供手动重试，明确 4xx 拒绝要求刷新并重新确认。409 的 blocking_resources 以结构化列表展示；409 的 job_id 找回已有清理任务，不新建替代 Job。
- 204 Workspace 删除确认后清除对应选择；202 Session 删除只表示已接受，显示 session_delete Job 状态、清理／保留共享内容计数，复用带版本和 Operation 核对的显式恢复。Job 注册保留在当前连接下，关闭确认窗不取消后台任务。
- CoreApi 接受 DELETE 后清除资源缓存与首轮回执，并使旧在途读取不能回填失效数据；会话 GET 的 404／410 不保留旧内容，ConversationPage 以不可访问占位替代旧对话。生命周期事件仍通过服务级 SSE 刷新界面。
- 普通分页遭遇 snapshot_expired 时最多从第一页重试一次，丢弃已累计旧页并保留筛选条件；Run 快照的续页失效则重新获取整个快照，不能拼接两个快照。写请求及其他 410 不进入分页恢复。首轮创建收到退役回执 410 后记录终态，不自动换键重建，保留可编辑草稿并要求显式新会话。

仅新增／调整客户端逻辑和生成契约，未修改 CoreService。原目录、共享引用、数据库升级及清理事务由服务端负责。

## 规划结果与 Build 交接（S47）

PlanOutcome 只使用当前代次 PhaseSummary.intent 和 Run.status 判断规划是否完成，不解析助手自然语言。Build 的内部 planning 阶段不代表用户切换为 Plan。只有 planning-only 的成功 Run 才展示新 Build 入口；页面上的状态继续服从 Run/SSE，断线时明确标记更新不可用。

计划文件来自公共 listRunOperations 的成功文件回执。完整分页后按操作时间处理同路径更新和删除，以 after_file_artifact_id 通过 Rust Channel 获取不可变内容或下载；不直接访问工作副本路径、数据库或 Python 类。预览有大小上限。源文件仍在服务管理的工作副本，进入原项目需要现有审核/应用流程。

Build 按钮读取新 Run/Session 状态，使用最新 ETag PATCH mode，然后固定幂等身份和 mode=build 请求接受新 Turn。连接变化不把未知结果当拒绝，迟到成功仍保留请求以便同键读回。普通历史页面切换不能隐式重发任务。

## 输入补全与技能选择

输入补全由`composer-completions.ts`负责条目和插入文本、`use-composer-completions.ts`负责作用域加载及键盘选择、`ComposerCompletions.tsx`负责分组和滚动呈现。Composer继续拥有草稿、发送及已有会话创建语义。Enter在面板打开时只确认选项，命令确认后输入框保留`/name `；技能确认后形成可移除标签，按资源ID去重，只移除斜杠选择片段，保留用户任务正文。标签随草稿作用域保存，失败重试保留，成功发送清除；请求通过`UserInput.selected_skill_ids`交给服务端加载冻结的技能正文。

已有会话／无工作区草稿通过轻量getCatalog读取技能，有工作区的草稿通过listSkills保留范围正确性。两者均复用CoreApi.list的分页快照与连接失效检查，前端只保留补全需要的元数据。命令和技能请求独立失败，输入法输入和多行换行不会被导航键处理误提交。

轨迹只包含输入、上下文组装、工具和回答，跟随会话标签及ContextOwner归属标识。`use-trace-contexts.ts`通过Rust既有传输读取`listSessionContexts`，按版本增量更新，按ID合并用量修订；旧会话的迟到响应不改变当前轨迹，失败显示重试并保留已读记录。来源详情复用ContextSources的版本和摘要核对，不把当前资源冒充历史输入。完整行为见[会话与轨迹](conversation-trace.md)。

## 按需确认任务关系

Composer默认以`development_action=auto`发送新轮次，不常驻任务关系控件，也不为该控件提前读取任务列表。仅当createTurn收到409 dependency_conflict，且Rust透传的`details.service.development_choice_required`严格为true时，显示TaskRelationControl。普通冲突、网络失败和同文案错误不触发选择。

确认只绑定当前连接／会话和完整输入（正文、附件、所选技能、Agent引用），修改输入后重新自动判断。歧义期间保留草稿，明确选择新任务或继续某任务后由用户重新发送，不自动发起第二次请求；本次成功后清除选择。明确选择后的网络中断重试继续使用相同请求正文和幂等标识。运行中steer仍沿用当前任务，无需任务关系选择。后台分类、未完成任务准入限制及文件归属规则保持原样。

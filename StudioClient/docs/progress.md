# 实施记录

## 开始实施：2026-09-12

用户明确授权正式实现，目录为 StudioClient，要求复刻 Demo、Rust 网络层、Tauri Channel、完整覆盖／架构／任务文档、完成后删除 Demo，并逐部分自动提交。

实现分支：`codex/studio-client`。初始跟踪文件无用户未提交改动；ClientPrototype 为此前生成的未跟踪原型，暂时保留作对照。

CoreService README 中旧统计与当前实现不一致；客户端统计以机器规范和实际 API 为准。服务整体发布及外部环境仍有自己的待验收范围，客户端不会用接口数量抹平这些边界。

## S01：架构与契约基线

- 建立正式客户端架构、功能清单、任务与实施文档。
- 从 OpenAPI `1.0.0-rc.46` 生成 149 个操作、111 条路径、300 个 TypeScript 模型和 Schema 分片，Rust／前端使用同一来源的操作目录。
- 核对 README 引用的 71 份 Markdown，记录文件摘要和章节入口；旧文档计数不作为客户端统计。
- `node scripts/generate-contracts.mjs --check` 通过；3 项契约测试通过，覆盖操作集合、并发／幂等头保留与 Schema 引用完整性。
- 提交主题：`docs(studio): establish architecture and CoreService contract baseline`。此部分不代表网络层或功能已经接入；后续状态独立追踪。

## S02：Rust 传输与 Channel

- 实现 Tauri 2 Windows 主工程、严格回环 HTTP、生成目录路由、响应／错误、版本／幂等头和取消身份。
- Rust SSE 支持 UTF-8／CRLF 分片、多行 data、心跳、有序交付、签名游标重连、410 恢复信号；不自动重试写操作。
- 系统文件选择、multipart 流上传、校验摘要后原子下载、连接设置及外部授权 URL 打开均在 Rust。
- React 唯一业务入口为 Channel bridge；普通浏览器中明确要求打开桌面客户端，不存在 fetch 降级。
- 12 项 Rust 传输测试及 5 项 Channel 测试通过；`cargo check --features desktop`、前端类型检查通过。首次桌面编译发现 Tauri 异步 State 参数必须返回 Result，按要求修正并重新编译通过。
- 本部分提交主题：`feat(studio): implement Rust transport and Tauri Channel bridge`。真实资源界面与业务流程继续 S03–S07。

## S03：视觉组件、主框架与真实资源状态

- 迁移已确认的主题、布局样式、图标、双字体、Markdown、高亮和 6px／1000ms 提示组件，保留视觉参考图；生产状态为空或服务读取结果，不装载原型 seed。
- 建立会话／资源导航、连接对话框、Channel 资源缓存、冻结分页、旧连接响应隔离、Schema 表单、原生上传／下载入口与结构化错误展示。
- 22 项展示测试及 7 项缓存／Schema 测试通过；构建和类型检查通过；浏览器验证无 Tauri 时只显示桌面连接要求，不直接请求服务。
- 发现条件 allOf 覆盖本体属性的问题，先用 WriteScope 默认字段回归测试复现失败，再修复 Schema 展开和生成 TypeScript 类型；定向复测通过。
- 独立 CoreService 联调实例使用 `.validation/core`、127.0.0.1:8766；不使用用户日常数据目录。详细会话、设置、工作流和活动页面继续 S04–S07，本部分仅完成基础层。
- 本部分提交主题：`feat(studio): migrate approved shell and service resource foundation`。

## S04：会话流、决策、上下文与变更

- 以真实消息／内容块替换演示回答。RunSnapshot 冻结分页、SSE 续订、按序／按增量去重、工具参数重写、失败前缀、最终权威消息及公开 reasoning 已接入。
- 输入框支持原生附件、当前 Run 引导、排队 Turn、取消、服务命令和补全；排队不切走当前执行。待审批和持久问题使用真实版本、代次和摘要，MCP／工作流结构化问题按服务提供的恢复 Schema 编辑。
- 实际上下文、固定消息、压缩／清空入口、调用、产物、进程、检查点、证据上传及受控恢复接入专用面板。
- 变更面板读取真实提案和 diff Artifact，逐文件决定与应用分离；应用构造冻结目标状态，重命名同时保护源和目标。确认前读取完整文件分页。
- 6 项事件投影、3 项变更请求、4 项会话操作测试通过；旧 ETag／迟到读取覆盖和过时审批复活均先失败后修复，定向复测通过。
- `live_core` 通过：启动独立 CoreService 与本地 OpenAI 协议测试服务，经 Rust 完成凭据引用、Provider、会话／版本化修改、真实任务、多个 SSE 增量、最终 Markdown、快照游标和上下文读回。此证据属于真实 CoreService＋本地模型协议联调，不是外部付费模型验收。
- 65 个请求校验器在构建前生成，生产 WebView 无需动态代码执行；CSP 检查用例通过。生成器保留带条件 allOf／oneOf 的本体属性。
- 预览后的分叉／分享／重放及异步 Job 结果串联继续 S07；完整设置和工作流编辑继续 S05／S06。
- 本部分提交主题：`feat(studio): connect conversations streaming and review workflows`。

## S05：模型、工作区与完整设置

- 延续 Demo 的 Provider 两栏界面与独立 ModelEditor，读取／保存真实 ModelProfile，保留其他模型和连接；模型编辑冻结原 Provider 版本，防止覆盖其他客户端更新。
- 三种协议、凭据引用／注册、独立 embedding、备用模型顺序、服务真实发现和测试 Job 已接入；发现结果必须补齐配置才成为可执行模型。
- 默认对话／意图／摘要模型、Memory 提取／检索、工作区覆盖、权限、执行／搜索／上下文、保留／安装／导出等服务配置有独立入口。Settings 只提交改变的顶层组，标签切换保留尚未保存的设置。
- 请求表单支持显式 null、条件必填项、数组／对象和查询参数；无效 JSON 不允许提交先前有效值。工作区修改从空覆盖开始，避免把继承值误写回项目。
- 3 项 Provider／设置测试、3 项 Schema 表单测试通过；补齐只监视当前界面的资源，防止已关闭页面继续反复请求。该场景先失败后修复并定向通过。
- 全部设置的高级配置入口保留 CoreService 公开字段；服务器诊断和外部连接结果不伪造。
- 本部分提交主题：`feat(studio): implement provider models and complete settings`。

## S06：工作流与原生调试

- ReactFlow 画布延续 Demo 的节点、工具栏、属性和底部调试区；五种节点依据服务能力启用，分支路由与普通执行边分开呈现。
- 完整 WorkflowDocument 是数据源，节点拖动只改变 display.studio；类型定义、状态、reducers、循环、绑定、权限、失败策略、子图固定引用／摘要均保留并可编辑。草稿及其源版本保留在本机。
- YAML 交由真实服务验证／转换，保存创建不可变编译版本；运行固定版本，未启用资源不能执行。版本／源信息和全部工作流操作可检查。
- 调试采用 RunSnapshot＋SSE，支持公共状态／子图／历史检查点、前后断点、单步、继续、取消、受限状态编辑／失败节点替换，以及真实审批／持久问题。
- 异步单步接受后等待后续 Run 版本再允许重复操作。检查点身份采用与属性顺序无关的比较，该回归先失败后修复。
- 7 项工作流前端测试通过；`live_workflow` 启动隔离 CoreService，验证图／YAML 往返、编译版本、无模型工作流启动、断点、公共状态写入、真实单步推进、结构化人工回答及成功终态（7.32 秒）。TypeScript 和 Vite 生产构建通过。
- 本部分提交主题：`feat(studio): implement workflow canvas and native debugging`。

## S07：预览、资源与后台任务

- 分叉、分享、检查点重放、上下文压缩与安装计划串联预览、确认和 Job；确认时固定摘要、版本和审核内容。历史检查点重放保留源 Run 当前代次，不能误用旧检查点代次。
- Job 按服务地址记录，接入实时事件及结果查询；Activity 显示任务、审批、Grant、进程、恢复、记忆提取和索引。关闭弹窗不会丢失后台任务入口；CoreService 未提供通用 Job 枚举 API，另提供按 ID 跟踪。
- MCP 专用连接、工具、授权页接入会话执行上下文、连接自身版本、目录摘要、OAuth 轮询；通用资源详情展示 Agent、Skill、Plugin 与 Memory 的实际内容／来源／诊断。
- 导入支持原生文件选择和 Rust 上传；Job 结果支持文件下载、打开新分支、检查安装资源、继续编辑转换工作流，以及显式打开分享链接。
- 完整操作菜单自动补入当前作用域与目标资源版本，保留 Schema 表单和详细服务要求。命令的 Job／分叉预览结果继续使用相同流程。
- 新增 UI 契约静态检查，核对源码请求的路径／查询／正文顶层字段。工作副本参数、检查点来源、进程代次、Job 与引用资源的版本隔离、旧连接迟到写响应均先复现后修复。
- 定向验证：预览串联 7 项、MCP 3 项、操作上下文 2 项、Job 注册 4 项、接入回归 3 项、UI 契约 1 项，以及状态缓存新增回归通过。TypeScript／生产构建通过。
- `live_resources` 两项真实 CoreService 联调通过（8.61 秒）：本地 Skill 安装计划／审批／执行／读回、记忆创建／关键词检索、工作区导出产物；独立副本捕获／逐文件接受／摘要和目标状态绑定的应用，并确认审核前原目录不变。
- 本部分提交主题：`feat(studio): complete reviewed operations and resource management`。

## S08：最终验收与交付

- 中文／英文覆盖 524 项静态界面文案与公共操作名称，补齐 Schema 字段名称；源文件与注释保持英文，本地化 JSON 使用 Unicode 转义。字体随客户端打包。
- 对照同一视口的原型与正式截图，修复额外 32px 外边距和主题卡片结构；卡片实测同为 434×99px。提示距离按钮 6px、垂直中心偏差 0。
- JSON 编辑器正确响应外部选择，同时保留尚未完成的本地 JSON；模型 ID 去空格后再判重；多行 Agent 指令使用文本域；diff 展示真实 hunk 行号。以上回归先复现后修复。
- 模态窗口包含初始焦点、Tab 循环、Escape 和焦点返回。工作流主字段按使用顺序显示，复杂类型／绑定完整保留。
- 移除前端操作目录中未使用的完整响应示例，验证器／第三方库分包、工作流按需加载，最大生产 JavaScript 分包约 362kB。
- 本批次唯一一次完整前端套件 89 项通过；之后 2 项最终界面回归定向通过。Rust 客户端全套 12 项、Node 契约 3 项通过；4 项真实 CoreService 联调已分别通过，未重复运行 CoreService 全套。
- Windows x64 exe 和 NSIS 安装包构建成功；最终二进制保持运行并创建窗口。校验值见 [交付产物](release-artifacts.md)。原生自动点击因 Computer Use 应用访问授权超时未完成，已如实列入验收边界。
- 架构、IPC、完整功能清单、149 个接口入口映射、开发、使用、运维、测试与视觉验收文档齐备。
- 已核对并停止 Demo（4173）、两个前端验收服务（1420／1421）和隔离 CoreService（8766）进程；删除 `ClientPrototype/` 与 `StudioClient/.validation/`，仅保留文档中的视觉基线证据。
- 本部分提交主题：`feat(studio): finish desktop validation and remove prototype`。

## D01：运行与调试说明（2026-09-12）

以下为该提交时的历史行为，后续 S09 已将默认启动方式改为 Sidecar。

- 新增 [运行与调试指南](run-and-debug.md)，提供依赖准备、两个终端分别启动 CoreService 和桌面客户端的命令，并说明默认端口与隔离调试端口、数据目录和连接地址持久化。
- 根据 Tauri 配置、Rust 初始化和 React 连接流程明确：开发版和正式版都不自动启动 CoreService，关闭客户端也不停止服务。本次没有改变进程生命周期或客户端代码。
- 补充 WebView DevTools、Rust CLI 输出与可选 CodeLLDB 断点配置、Python 模块调试参数、正式构建、停止流程和常见问题；可选 IDE 配置明确标注尚未实机验收。
- 核对 npm／Cargo 脚本、CoreService CLI 参数、`tauri dev --help` 及文档链接。纯 Markdown 变更，不重复运行程序测试套件或构建安装包。
- 本部分提交主题：`docs(studio): explain running debugging and service lifecycle`。

## S09：CoreService Sidecar（2026-09-12）

- 默认模式改为内置 CoreService：Tauri setup 自动启动，连接命令通过 Channel 返回就绪地址、模式、数据目录和日志。保留显式外部模式，客户端不会认领或终止外部服务。
- Tauri `externalBin` 打包原生启动器，资源目录携带固定 Python 3.12.14、CoreService wheel 和全部锁定运行依赖（包含 sandbox extra）。保持真正的解释器、venv、包元数据及 vendor ripgrep，无须最终用户安装 Python／uv。
- 系统分配回环端口，私有就绪消息绑定本次随机启动身份。内置开发／正式数据分别使用 `core-dev`／`core`，不迁移 `~/.zeek`；Job 本地记录按数据目录识别内置服务。支持独立 `STUDIO_PROFILE_DIR` 验收目录。
- 请求桥接在未就绪及切换失败时拒绝业务请求，取消全部旧连接传输。退出采用私有控制管道、EOF、启动等待取消及超时清理；Windows Job Object 在创建 Python 子进程前建立拥有关系。
- 工作区真实创建测试先复现超时，定位并隔离传给 Git 子进程的控制 stdin；随后数据锁冲突测试复现了主线程关闭读取中管道的阻塞，修复后两项定向通过。未修改 CoreService 业务源码。
- 94 项前端、18 项 Rust 常规、3 项 Node 契约通过；4 项真实 Sidecar 生命周期和 3 项随包运行时用例分别通过。类型、文案和契约检查通过；没有重复 CoreService 全套测试。
- Windows 完整安装包已构建；实际桌面窗口自动启动随包服务，健康检查正常，关闭窗口后客户端退出码为 0 且服务停止。首次受限沙箱中的窗口探测失败未计入通过证据，随后在正常桌面环境完成验证。
- 更新架构、IPC、功能清单、使用、运行调试、运维、测试和交付说明；本部分提交主题：`feat(studio): bundle and manage CoreService sidecar`。
- 最终随包程序再次通过桌面窗口、健康、真实工作区创建及正常关闭验证；控制入口源码与 release 副本哈希一致。安装包大小 55,454,750 字节，校验值见 [交付产物](release-artifacts.md)；临时验收数据已清理。

## S10：一体化标题栏（2026-09-12）

- 移除独立的系统标题栏，把最小化、最大化／还原、关闭按钮放入原有 57px 顶部导航。保留深浅主题、图标、1000ms／6px 提示、键盘焦点和窄窗口适配。
- 顶部空白、标题和品牌文字使用 Tauri 原生拖动区域，选择框、业务按钮和窗口按钮排除拖动；原生尺寸变化同步最大化状态，关闭调用正常窗口关闭 API，继续执行 Sidecar 退出清理。
- 窗口控件位于网页弹窗上方，可在弹窗打开时操作；修正空态中的旧服务说明，明确退出 Studio 会停止内置服务。
- 6 项新窗口用例和 22 项展示用例通过，类型／文案检查和桌面构建通过。独立真实桌面验证系统装饰关闭、窗口按钮／双击操作、弹窗层级及关闭后的服务清理，深浅主题截图已保存。
- 更新架构、运行、测试和交付文档；提交主题：`feat(studio): integrate window controls into the content header`。
- 最终 800px WebView 视口的标题栏未溢出，实际鼠标悬停提示距按钮 6px；更新深浅主题顶部截图和安装包校验值。仅运行受影响测试，没有重复完整套件。

## S11：弹窗留白与工作区入口（2026-09-12）

- 修复新通用弹窗内容区漏掉内边距的问题；内容使用 24px 留白，底部使用 16px／24px 留白并靠右排列按钮，空参数网格不再占据额外空间。窄视口保持可滚动正文和固定可见底部。
- 首页增加「打开文件夹」，侧栏 Workspace 旁增加文件夹图标，保留延迟提示。Rust 原生目录选择通过 Channel 返回；注册前读取完整分页并复用已有目录，取消不写入，切换连接后不继续提交或选择迟到结果。
- 新建会话改用 620px 专用弹窗，工作区显示名称／路径、默认当前选择；可直接打开另一目录，保留无工作区、标题、Agent、模型和两种执行模式。默认 Agent／模型省略后由服务继承，创建成功同步工作区并进入会话。
- 先用回归用例复现缺少工作区选择器，再完成修复。8 项目录行为、2 项入口状态、2 项会话创建和 12 项既有相关测试通过；默认字段省略断言另作定向确认。类型和 544 项静态文案检查通过，Windows 安装包已构建。
- 实际 Tauri 窗口测得正文 24px 内边距，输入框／底部按钮距含边框的外缘 25px。800×600 无文档横向溢出，正文滚动且底部按钮可见；保存双主题、中文和高级字段截图。
- 系统目录选择器弹出已验证，自动确认因桌面焦点限制未通过。后续使用真实 Rust Channel 注册隔离测试目录，再用实际界面创建并读回会话，确认 workspace_id 正确、默认 build／trusted_local，正常退出后 Sidecar 停止。未把替代验证算作原生选择器端到端通过。
- 更新架构、使用、功能、测试和交付文档；提交主题：`fix(studio): improve workspace onboarding and session dialogs`。

## S12：创建 Provider 时输入 API Key（2026-09-13）

- 先用回归测试复现创建窗口只有 credential_ref、没有 API Key 输入的问题，改为专用创建表单。名称、协议、接口地址、认证、保存位置和启用状态直接显示；模型、embedding、备用模型完整保留在高级区域。
- 默认 API Key 密码框，另支持环境变量、已有凭据引用和无认证。先验证完整 Provider／Credential 请求，再通过既有 Rust／Channel 调用 createCredential，返回 ID 后自动创建 Provider。
- 密钥与 Provider JSON 草稿分离，凭据成功后清空输入；意外错误中的输入值会被替换。凭据失败时不继续创建 Provider，钥匙环不可用提供明确提示，不自动降级。
- 凭据和 Provider 分两步写入，局部成功保留引用并提示；重试复用凭据及相同请求语义的幂等键，不盲目撤销可能已被引用的凭据。切换连接时停止后续写入并要求重新打开表单。
- 10 项新增用例与 6 项 Provider／UI 契约／焦点回归通过；连接切换按钮保护补充后仅定向重跑创建文件的 10 项。类型、564 项静态文案和 Tauri／NSIS 构建通过。
- 真实桌面界面使用无效测试密钥，经过 Rust／CoreService 得到 system_keyring／available 凭据，Provider 自动绑定引用。Provider 回执、日志和前端 localStorage 未包含明文；检查隔离数据库密文并用该测试主密钥解密比对通过。没有向外部 Provider 发送请求。
- 700px 窗口保持 24px 内边距，密码框在 1440×960 首屏可见；800×600 无横向溢出、底部按钮可见。深浅主题与中文截图已保存。正常关闭后 Sidecar 停止；隔离钥匙环项、测试数据和临时脚本已清理。
- 本部分提交主题：`fix(studio): accept API keys when creating providers`。

## S13：Workspace 对齐与模型参数边界（2026-09-13）

- 输入区 workspace-chip 原先没有样式定义，SVG 按行内基线排列且文字继承较大字号。补充 inline-flex 垂直居中、29px 最小高度、12px 字号、6px 图文间距和水平留白；工具栏控件间距从 5px 改为 8px。没有改变点击行为或请求逻辑。
- 只读核对 OpenAPI、ModelProfile、会话／Turn／Agent 模型、ModelFactory 和上下文预算逻辑。当前 reasoning 仅为公开推理能力布尔值，没有思考强度或预算映射；输入和输出上限必填，没有独立总上下文窗口字段。保留准确字段语义，没有增加无效参数或隐式换算。
- 用 Python -B 执行 6 组无写入模型校验，分别确认现有字段、reasoning 布尔值被接受，以及思考强度／预算／替代或新增窗口字段被拒绝。报告见 [模型参数支持核对](model-parameter-support.md)。
- TypeScript／生产前端／Tauri／NSIS 构建通过。真实 WebView 在 1440px 深浅主题和 800px 中文视口测得标签与附件按钮均为 29px、中心偏差 0、控件间距 8px、图文间距 6px，工具栏无横向溢出；窄窗口关闭上下文侧栏后截图。
- 代码变更仅为 CSS，因此没有新增或重复业务测试套件；正常关闭测试窗口后 Sidecar 停止，隔离数据和脚本已清理。CoreService 目录无代码变更。
- 本部分提交主题：`fix(studio): align workspace badge and document model limits`。

---
status: expired
reviewed: 2026-10-18
---

# StudioClient 当前架构

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

状态：当前实现说明，按 2026-10-13 源码核对。历史设计、版本适配和验收记录不混入当前架构，见根文档索引的历史栏目。

## 系统职责与进程

StudioClient 是 Tauri 2 桌面客户端。React 负责展示和交互草稿，Rust 负责 CoreService 的 HTTP/SSE、文件传输和本机命令，CoreService 负责执行、权限、任务、工作区、持久化、凭据和恢复。界面不模拟业务成功，不在连接失败时使用假会话或假用量。

```mermaid
flowchart LR
    React[React UI] -->|invoke + Channel| Commands[Tauri Commands]
    Commands --> HTTP[Rust HTTP / SSE / File Transfer]
    HTTP <--> Core[CoreService]
    HTTP -->|Responses and Events| Projection[Client Cache and Run Projection]
    Projection --> React
    Commands --> Manager[Managed Service Lifecycle]
    Manager --> Launcher[Native Sidecar Launcher]
    Launcher --> Python[Bundled Python Runtime]
    Python --> Core
    Commands --> Local[Directory Picker / Fonts / Diagnostics]
```

业务消息经每次调用传入的 Tauri Channel 返回。`invoke` 完成只说明命令调度结束，不能代替 HTTP 响应、SSE 终态或文件传输结果。普通调用以 `request_id` 隔离，订阅以 `subscription_id` 隔离；取消客户端请求/订阅不会隐式取消服务运行。

默认 managed 模式由 Rust 启动随包 CoreService。服务绑定 `127.0.0.1:0`，完成初始化后通过私有 stdout 返回实际地址和随机启动身份。启动超时为 60 秒，连接和 UI 业务请求等待同一次就绪结果，不扫描固定端口。external 模式仅连接已经运行的回环服务，不启动或认领其进程。

Sidecar 包含原生启动器、Python 3.12.14、按锁文件安装的服务 wheel/依赖、真实包元数据和工具资产。源码在 `CoreService/src/`，安装后仍属于 `zeekagent` Python 包；目录布局不改变 `python -m zeekagent` 入口。

父进程控制管道独立持有且不由普通工具子进程继承。关闭 Studio 先取消传输，再请求服务优雅停服，超时停止拥有的进程树。Windows Job Object 与控制管道 EOF 处理异常退出。切换外部连接后，本次已经启动的内置服务保留到 Studio 退出，避免仅切换页面立即中断其中任务。

## 源码模块

以下路径相对 `StudioClient/`；完整项目目录以根项目结构文档为准。

| 模块 | 当前职责 |
|---|---|
| `scripts/` | OpenAPI、模型、静态请求校验、Provider 锁元数据生成及 Sidecar 准备 |
| `src/contracts/` | 可追溯到规范的请求/响应类型、操作目录与静态校验器 |
| `src/bridge/` | 前端唯一 IPC 边界、Channel 生命周期和文件/SDK 命令 |
| `src/state/` | 资源缓存、分页、连接隔离、事件投影、Job 观察及恢复状态 |
| `src/features/conversation/` | Composer、主/子 Agent 会话、紧凑活动、上下文、轨迹、模式交接和按需恢复 |
| `src/features/docking/` | Dockview 面板、共享会话标签、布局持久化和小窗口检查器 |
| `src/features/providers/` | 目录、创建/编辑、认证、模型、发现、SDK 和依赖删除 |
| `src/features/workspaces/` | 注册、服务端目录状态、归档、删除和重新关联 |
| `src/features/workflows/` | 文档、画布、版本、节点/绑定编辑及调试 |
| `src/features/settings/`、资源/活动模块 | 当前设置、来源资源、后台任务与人工决策 |
| `src/locales/`、`src/styles/`、`src/brand/` | 本地化、双主题/字体、布局和共享品牌资产 |
| `src-tauri/src/commands/`、`bridge.rs` | Tauri 白名单、请求隔离、连接及本机功能 |
| `src-tauri/src/transport/` | HTTP 路由、错误、SSE、上传/下载与完整性检查 |
| `src-tauri/src/sidecar/` | 服务就绪、目录身份、进程拥有关系和退出 |
| `sidecar/` | 启动器、Python 入口、SDK 安装入口和包完整性检查 |
| `tests/`、`src-tauri/tests/` | 前端、契约、传输和隔离真实服务联调 |

模块按业务内聚拆分，源文件不超过 1,500 行。验证临时日志、截图、报告和隔离 profile 归根 `.dev/studio-client/`，不进入产品源码和提交。

## 请求、安全与错误

Rust 仅接收从 OpenAPI 生成的 `operation_id`，前端不能提交任意 URL。路径参数逐段编码，查询和头按契约构造。当前外部连接限回环，HTTP 不使用代理、不跟随重定向，生产 CSP 不赋予 React CoreService 或任意远端访问能力。

写操作遵循版本和幂等要求。新逻辑操作使用新键，结果不确定的重试沿用原请求身份和正文；412 不静默改成新版本覆盖，未知结果不自动重放。前端切换连接或会话后丢弃迟到的读取和写反馈，防止新作用域被旧请求污染。

普通 HTTP 总/读取上限为 60 秒，首条消息创建为 90 秒，连接超时为 5 秒；普通响应最多 32 MiB。响应保留 HTTP 状态、ETag、Location、Retry-After、X-Request-ID 和结构化诊断；204 与 JSON null 的处理有明确边界。

上传由 Rust 读取用户选中的文件。下载流入同目录临时文件，长度与 SHA-256 一致后才原子替换目标，失败不覆盖原文件。OAuth 外部 URL 仅允许显式打开 HTTP(S)。客户端不保存 Provider 明文密钥或将请求正文写入日志。

本地凭据错误与远端模型错误由服务分类，客户端显示可操作说明；原始 SDK 请求/响应及密钥不作为 UI 错误正文。安全请求规则与业务权限由各自层负责，打开表单不等于授权执行。

## 状态、事件与历史

RunProjection 从服务冻结快照恢复运行、消息、审批、问题、输入和调用列表，完成分页后从 `snapshot_cursor` 继续 SSE。Rust 解码 UTF-8 分片、多行 SSE data、CRLF、心跳和签名游标；410 要求重建快照，不静默跳到最新。

消息用 `message_id`、尝试、块和增量索引保持身份与去重，工具参数重置单独处理。不同模型尝试的内容不拼成一个成功回答。同块的高频文本/工具参数增量以 50 ms 合并 UI 通知，终态和人工决策即时发布。

状态不变的心跳不触发整个资源集合刷新；全局流按资源范围失效。客户端辅助事件队列最多保留 1,000 个非增量事件，服务消息与 Context 才是轨迹历史的主要来源。此队列不是永久事件档案。

会话只展示紧凑工具摘要、独立回答和关键决策。轨迹由规范消息、工具执行证据与实际 Context 投影，只有输入、上下文组装、工具和回答四类；不展示思考正文、心跳或通用阶段/生命周期事件，也不增加一份轨迹数据库或完整提示词副本。

`useTraceContexts` 通过 `listSessionContexts` 从版本 0 分页读取，再按 `next_version` 增量更新；同 ID 的用量修订合并到已有 Context。来源展开继续校验版本和摘要，不把当前文件或资源冒充模型调用入口观测的历史来源。工具名来自已观测的调用参数；`tools_parameter_present=false` 时，空列表不证明模型实际没有工具。

## 主/子 Agent 视图与任务模式

主会话和子 Agent 标签共用上方标签栏。`ConversationPage` 的当前调用选择经 `ContextOwner` 同时驱动上下文、轨迹及底部 ContextStatus；面板用归属标识说明所属 Agent，同名子调用用序号区分。不再常驻上下文所属下拉框，也没有 RunDetails/Agent 任务独立面板。

上下文展示模型调用入口 `on_chat_model_start` 捕获的 observed 输入，排除未来请求的 projection。这不证明远端已经收包或推理成功：本地凭据解析或连接随后失败，也可以保留 observed 记录。尚无观测、读取失败和未知值分别呈现，不用另一 Agent 的输入估计替补当前视图。底部 Token 不足 1,000 显示整数，K/M 显示两位小数；执行状态和计费分别看 Attempt/Run 与 Provider usage。

当前内置主模式为 `ultrabuild`、`deepbuild` 和 `plan`，UI 显示 UltraBuild、Build 和规划。默认无覆盖时选择 Build。服务/工作区默认用于新会话，已有会话保留自己的模式；自定义主 Agent 继续来自实际声明。

活动任务在 UltraBuild 与 Build 之间通过 `switchRunMode` 交接，携带预期版本、代次和幂等身份，不能用普通会话 PATCH 替代。UI 观察 `getRunModeSwitch`，显示 preparing/draining/waiting_processes/waiting_input/waiting_approval/recovery_required；完成后接入 `target_run_id`。

交接期间阻止新的发送/选择，命令等待完成或由用户明确停止，未知副作用、失联效果及未发布命令结果先核对后恢复。问题、待输入和尚未执行且摘要一致的审批意图在交接事务中转到目标 Run；切换完成后目标可处于 waiting_input/waiting_approval，不自动回答或批准。进度和文件归属由 CoreService 保存，归属只限定当前开发任务；模式往返不释放该任务归属，回到 UltraBuild 可恢复原负责人。已确认效果不以重新发送原任务重复执行。

普通输入默认 `development_action=auto`，只有服务返回结构化 `development_choice_required=true` 才要求人工选择任务关系。歧义选择绑定完整输入和当前作用域，修改正文/附件/技能后重新判断；不会仅依据错误文字猜测任务关系。

## 技能、Provider 与工作区

`/` 补全按命令和技能分组，键盘上下键、Enter、Esc 与输入法保护共用；技能选择形成按 ID 去重、可移除的标签。首轮、后续轮次和 steer 用 `UserInput.selected_skill_ids` 提交，服务在安全边界加载冻结正文并检查 Agent 范围，子 Agent 不继承不受约束的技能集合。

Provider 创建与编辑共用专用表单，认证草稿与公开配置分开。凭据保存后提交引用；Provider 更新保留未编辑定义、原来源作用域和版本保护。删除显示实际依赖，解除会话模型引用必须是显式动作，后端活动任务和其他引用保护继续存在。

SDK 安装通过 `provider_runtime` 本机命令，仅接受实际随包 ID、inspect/install 和代理环境变量名。Rust 绑定当前 managed 服务的数据目录和进程拥有关系；external 服务自行运行 CLI 安装。安装成功不证明云账户可用或模型能力通过。

工作区目录状态通过服务公开 `getWorkspaceAvailability` 读取，由 CoreService 所在主机判断。客户端不再提供 `inspect_workspace_directories`。目录重新关联、身份/版本冲突和活动任务保护由服务处理，UI 不自动创建空项目。

当前 Agent 直接读写注册工作区，变更面板展示记录差异。Git、分叉、重放、分享、压缩与安装继续绑定具体目标、版本及预览；固定消息功能已从 API、UI 和专用数据格式移除。执行环境在创建会话时固定，权限可对后续工具调用即时生效，模型/思考配置用于后续轮次。

## 工作流与面板状态

工作流支持 Agent、Branch、Approval、MCP Tool、Subgraph 五类 V1 节点；代码节点不伪装成可运行能力。保存形成不可变版本，执行/调试绑定版本，权限上限、检查点和未知效果仍由服务控制。

React Flow 的测量、拖动、断点和选中状态留在 UI；文档保留语义、绑定、连线和位置。改名只更新契约定义的节点引用，不遍历修改任意字符串。未保存草稿连同源版本保存在客户端，提交仍绑定原资源版本。

Dockview 只负责布局，当前面板为 conversation/changes/context/trace/processes/checkpoints。React 内容共享状态，业务订阅仍归会话；移动面板和恢复默认尽量复用实例与草稿。小窗口按可用宽度收起左侧和右侧检查器，临时覆盖展开不覆盖长期宽布局。

布局保存已知面板、组、尺寸和选择，不含消息、密钥或请求正文。未知版本、移除面板和不可恢复结构返回默认布局；浮动窗口限制在应用内，禁止外部 popout。

## 数据与交付边界

managed 正式数据使用 `app_local_data_dir/core`，debug 使用 `core-dev`；连接配置位于 `app_config_dir`。日常启动使用默认目录，不依赖 profile 脚本；`STUDIO_PROFILE_DIR` 仅用于可选的隔离验收，隔离服务数据/日志/连接，WebView 外观偏好另行持久化。当前数据库为 current-8，既有格式不匹配明确拒绝，无旧升级链或自动删除；开发空库重置必须由维护者明确执行。

客户端持久化外观、布局、工作流草稿及必要观察信息；规范会话、执行账本、Agent 任务、调用、产物和检查点仍属于服务。移除某个面板不会删除被恢复/回放共用的数据。

Tauri 资源复制前清理当前构建 profile 的受控 `core-runtime` 副本，随后复制当前包，避免旧 Python 模块或 dist-info 残留。真实运行时完整性检查需覆盖最终 debug/release 副本。前端热更新、debug 重建和 release 安装包是不同交付层，不能互相代替。

当前 API 类型和路径以规范 OpenAPI 自动生成为准；界面接入、协议测试、真实服务联调、外部账号和跨平台验收分别记录。进一步操作见 [使用指南](../../guides/studio-client.md)、[运行与调试](../../guides/development.md)、[面板与轨迹](../../../implementation/studio-client/panels-and-trace.md) 和 [Provider 与模型](../../../guides/providers-and-models.md)。

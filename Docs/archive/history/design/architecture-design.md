---
status: expired
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# ZeekAgent CoreService 架构设计

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


> **已过期（2026-10-19）**：本文保留旧 Build／UltraBuild 阶段的设计、实现或验收证据。ZeekAgent 现已统一为唯一执行体系，本文不能作为当前功能或执行规则。请以[新的设计与实现入口](../../../design/architecture/agent-execution.md)为准。

[返回文档总索引](../../legacy-documentation-home.md)

> 版本：1.0-rc1，设计定稿候选；更新日期：2026-09-06。  
> 状态：蓝图全文、官方能力与 D01–D35 决策已闭合；待用户整体确认后开始实现。尚未生成实现代码或运行依赖组合验证。

## 1. 文档契约与范围

需求来源为 [功能设计蓝图](../../design/requirements/pre-design.md) 的全部 16 章及 V1/V2 附录。原蓝图已有用户改动，保持原文不动；本组文档负责追踪需求、记录修正建议和承接最终架构。

- [需求覆盖矩阵](../../design/requirements/requirements-coverage.md)：原始需求、交付阶段和服务端验收观察点。
- [架构决策记录](../../design/decisions/original-decisions.md)：用户已确认事项、当前问题及后续决策树。
- [LangGraph 能力核验](../../design/research/langgraph-capability-audit.md)：编排、流、中断、恢复、中间件的官方依据。
- [LangChain 集成核验](../../design/research/langchain-integrations-audit.md)：存储、MCP、OAuth、Skill、摘要的官方依据。
- [技术栈与依赖边界](../../design/architecture/technical-stack.md)：已选框架和辅助库、明确排除项及锁版门槛。
- [REST、SSE 与运行契约](api-runtime-contract.md)：资源路径、关键字段、状态转换、事件补发和恢复行为。
- [存储、配置与工作流契约](storage-workflow-contract.md)：业务表、目录与合并规则、工作流类型和编译边界。
- [完整 API 参考](../../reference/api/api-reference.md)、[数据模型](../../../reference/api/api-models.md)、[SSE 事件](../../../reference/api/api-events.md)：逐接口文档。
- [OpenAPI YAML](../../../reference/api/openapi/openapi.yaml)、[单文件 JSON](../../../reference/api/openapi/openapi.json)：机器规范及其[验证记录](../../reference/api/openapi/validation-report.md)。

所有代码、测试、打包配置和文档均限定在 `CoreService/`。本服务提供 UI 所需的完整数据和控制接口，包括图模型、补全目录、审批、diff、上下文用量、导出和调试；客户端画布、按钮、面板、快捷键和组件不在本次实现范围。

V1 的工作流、Plugin、Gist 分享、分叉、压缩、记忆与调试功能保留。唯一已确认的节点阶段迁移是 D29：Python/JS 工作流代码节点及其专用运行时/依赖构建移到 V2，V1 保留其余五类节点。其他实施分阶段只表示依赖顺序，不自行推迟需求；V2 保留边界和演进接口，不提前实现。

## 2. 已确认的产品边界

| 决策 | 用户已确认内容 | 架构后果 |
|---|---|---|
| D01 | 单用户、本机统一服务，管理多个工作区，多客户端可连接同一会话 | 同会话单主任务执行，跨会话允许并行；服务负责运行生命周期 |
| D02 | 跨平台 Python 包，通过 wheel + uv 安装；用户提供 Python/uv | V1 验收 Windows x64、macOS x64/arm64、Linux x64；独立安装包后续补充 |
| D03 | 受信任本机执行与隔离执行并存，允许额外沙箱依赖 | V1 Shell/stdio MCP 保留隔离；代码节点后由 D29 移V2；隔离不可用不能静默切本机 |
| D04 | 可写会话使用独立工作副本，Git 优先 worktree，审核后合入原目录 | 对话分叉和文件恢复不能覆盖共享原目录；接受变更需要冲突检测 |
| D05 | 仅请求规划时停止于计划；Plan 必须由用户显式切换 Build | 意图分类不具备提升权限或授权执行的能力 |
| D06 | 统一使用 `~/.zeek/zeek.db`，项目目录仅存配置 | 用户/项目记忆和无工作区会话统一管理，产物与副本另存用户目录 |
| D07 | 本机 Docker 兼容引擎提供 Linux 容器沙箱 | Windows/macOS 原生构建显式选本机模式 |
| D08 | 副本包含受控未提交/未跟踪改动，非 Git 使用快照 | 依赖/缓存/密钥不默认复制；子 Agent 冲突写串行 |
| D09 | 安全边界接收引导，取消/排队独立，客户端关闭后继续 | 模型/模式下一轮生效，执行生命周期与连接解耦 |
| D10 | 高危操作逐次确认，普通越界/网络可复用精确授权 | 分叉重新校验授权，原目录权限不能由副本路径继承 |
| D11 | 阶段允许跳过，按变更和项目规则验证 | 保留阶段可观测性和最多三次修复 |
| D12 | 接受官方 v3 流和新 MCPAdapter 的 beta 状态 | 精确锁版本，用薄适配保持公共协议稳定，并做针对性兼容验证 |
| D13 | StateGraph + create_agent；明确不引入 Deep Agents | 不依赖 deepagents 包或其专属中间件；继续复用本体 Agent、工具、中间件和子图 |
| D14 | 类型化工作流 I/O、受限表达式、有界循环 | V1 五类节点遵循同一契约；跳过须有合法替代输出；代码节点按 D29 归 V2 |
| D15 | 节点断点、super-step 前进、State 检查 | 子 Agent 完整公开事件/上下文；内部断点仅对显式可调试子图开放 |
| D16 | 标准渐进 Skill 读取与 use_skill 兼容；明确指令边界 | 在 D13 约束下接入本体接口，不使用 Deep Agents SkillsMiddleware |
| D17 | 保留20/50轮目标，但 token 预算优先；pin 超限明确暂停 | 摘要复用框架，轮次/固定内容/分层由单一策略协调 |
| D18 | 自动记忆默认关闭；启用后成功任务且无待处理输入时异步提取 | 短会话按需摘要、去重、退出保留队列，三次失败通知 |
| D19 | 任意已保存消息分叉重建上下文，checkpoint 恢复留在原执行线 | 不克隆运行中的工具/审批/子图现场；显示实际恢复边界 |
| D20 | 分文件或整批审核含增删/重命名/二进制；接受只应用文件 | commit/push 必须有用户明确指令，Git 写操作经受控入口 |
| D21 | 本机访问无需客户端配对凭证 | 不提供客户端登录/配对/token注册；本机客户端同一信任主体 |
| D22 | 中英文关键词检索，永久保存不等于每轮注入 | Store 为事实源、索引可重建；人工删除抑制旧来源重复提取 |
| D23 | V1 文本/图片，其他附件解析后续；三协议必选；2026-09-13 增补为全目录内置接入、SDK 按需安装 | 原历史不丢失，只展示公开 reasoning 和实际注入来源 |
| D24 | Gist 默认公开且发布前预览 | 发布与精确预览版本绑定；本地导出范围可选 |
| D25 | .plan/、内置 Python Agent、标准 Skill 目录；明确覆盖/作用域 | 列表整项替换，子目录 AGENTS 按文件作用域，clear 保留历史 |
| D26 | 多 Plugin、独立依赖、全名解决歧义、安装计划审批 | 新导入严格校验、生态读取带诊断宽容，失败不激活 |
| D27 | 采用可配置运行/保留默认值 | 子Agent5、模型并发10、工具120秒、任务60分钟、事件7天、checkpoint100、备份5份 |
| D28 | 按目标/用途授权网络，隔离出口受控；宿主 MCP 显式受信任 | API 仅回环绑定、检查 Host/Origin，不增加配对凭证 |
| D29 | Python/JS 工作流代码节点及专用依赖构建移 V2 | V1 五类节点；拒绝 type:code，不影响既定 Shell/Plugin 功能 |
| D30 | 重启自动恢复持久队列和可判定安全任务 | 待审保持待审，外部副作用结果不确定则暂停核对 |
| D31 | V1 非交互 Shell、流式输出、可管理后台任务 | 查询/停止、超时/进程树取消；交互 PTY 后续 |
| D32 | 接受 V2 原生增量优化、更新权限复核和同步授权重验证 | 保留全部 V2 目标，代码节点新增列入该阶段，不提前实现 |
| D33 | 凭据仅系统钥匙环支撑的加密保存或环境变量；无口令备选 | keyring + cryptography，设施不可用需修复或改环境引用，不做应用主口令/解锁接口 |
| D34 | Tavily 默认搜索、Brave 可选 | 搜索独立凭据/计费，未配置明确诊断；web_fetch 按网络权限独立使用 |
| D35 | 接受辅助技术栈整组选择 | Python3.12、Pydantic2、SQLAlchemy2/Alembic、JSONLogic 等；精确锁版与验证在实现阶段执行 |

产品与技术选择已经记录完毕。以下模块、字段、约束与配套契约构成此次提交审阅的完整方案，不再把已决问题留给实现者猜测；精确包版本、平台兼容性和故障恢复验收是实现阶段的验证工作，不冒充已通过的结果。

## 3. 技术栈与复用顺序

| 层 | 基础方案 | 状态与选择理由 |
|---|---|---|
| 语言 | Python 3.12 | D35 已选构建/验证基线；更新解释器兼容性另行验证 |
| 服务 | FastAPI + ASGI 服务进程 | 用户指定；用 lifespan 管理连接和后台任务资源 |
| 数据契约 | Pydantic 2、OpenAPI、显式版本字段 | D35 已选；内部 Graph State 不直接成为外部协议 |
| 图编排 | LangGraph `StateGraph`、子图、条件边、`Send`、原生 checkpointer | 用户指定，优先使用框架执行原语 |
| Agent 循环 | LangChain `create_agent` 作为内层子图 | D13 已确认；不重复编写模型调用与工具循环 |
| 模型 | LangChain 模型适配器；三类协议为 V1 必选能力 | OpenAI Chat、Responses、Anthropic Messages；其他 Provider 按适配包启用 |
| 流事件 | LangGraph v3 异步流 + Zeek 事件映射层 | D12 已接受 beta；公共 SSE 契约不暴露框架对象 |
| HTTP SSE | FastAPI 原生 `EventSourceResponse` / `ServerSentEvent` | 官方从 0.135.0 提供；无需先自行实现 SSE 编码器 |
| 短期状态 | `AsyncSqliteSaver` | 面向异步服务；由官方组件建表与迁移 |
| 长期记忆 | 官方 SQLite Store，面向 `BaseStore` 接口 | SQLite 包及 API 已有官方证据；语义扩展需平台安装验证 |
| 业务数据 | SQLite + SQLAlchemy 2 async / aiosqlite / Alembic | D35 已选；ORM只管应用表，不接管框架内部表 |
| MCP | `langchain.mcp.MCPAdapter` | D12 已选定 beta 新路线；复用其协议/认证，旧 adapters 仅保留历史比较，不建立双主实现 |
| Skill | 本体 AgentMiddleware/工具入口 + 轻量 Skill 目录与激活策略 | D13 排除 Deep Agents；D16 行为保留；官方 LangChain 教程支持该接入方式 |
| 文件/搜索/Shell | 受控文件工具；优先评估本体 FilesystemFileSearchMiddleware 和执行策略 | 保持权限与跨平台行为；ShellToolMiddleware 的 interrupt/HITL 限制不能被忽略 |
| 工程 | uv/setuptools、锁文件、ruff/mypy、pytest | D35 已选；依实际验证结果报告组合可用性 |

以上能力依据官方文档，不代表已经安装或运行成功。FastAPI 的生命周期与 SSE 依据分别见 [lifespan](https://fastapi.tiangolo.com/advanced/events/) 和 [SSE](https://fastapi.tiangolo.com/tutorial/server-sent-events/)；uv 提供依赖锁定与同步机制，见 [locking and syncing](https://docs.astral.sh/uv/concepts/projects/sync/)。

采用顺序：LangGraph/LangChain 现成组件 → 薄策略适配 → 符合已确认约束的生态组件 → 经证据确认缺口后的自研。D13 明确排除 Deep Agents 完整 harness、`deepagents` 包及其专属 Skills/Filesystem/SubAgent 中间件。依赖锁定时检查直接和传递依赖，不为复用某个功能暗中带回该包。

### 3.1 不依赖 Deep Agents 的能力组合

| 能力 | 复用的本体接口/组件 | Zeek 仍需补充的产品策略 |
|---|---|---|
| 主/子 Agent | create_agent、工具、子图与 Send | 五角色、任务输入裁剪、强制提及、并发/深度、摘要和权限交集；不另写 ReAct 循环 |
| Skill | AgentMiddleware、受控 read_file/use_skill、官方 skills 教程模式 | 标准目录/frontmatter 发现、来源覆盖、启禁、激活去重、资源权限及事件 |
| 摘要 | SummarizationMiddleware | 轮次分层、pin、预算与预览；一个协调策略负责裁剪 |
| 搜索 | FilesystemFileSearchMiddleware | 工具名映射、路径授权、gitignore/回退语义与二进制分发验证 |
| 审批/恢复 | HumanInTheLoopMiddleware、interrupt、Command | 操作指纹、授权范围与撤销、副作用日志及服务 API |
| Shell | 本体执行策略按能力评估，配合受控命令入口 | 持久 Shell 中间件当前不支持 interrupt/HITL；审批必须在可恢复的图边界完成，运行/取消/输出需匹配 Zeek 契约 |

官方 LangChain 的 [Skills 模式](https://docs.langchain.com/oss/python/langchain/multi-agent/skills)提供轻量 middleware/工具接入方法；教程自定义类不是可直接导入的内置 `SkillsMiddleware`。可复用点与限制详见两份能力核验文档。本体缺少的标准目录管理等产品逻辑可以薄适配，不借此重造图运行时或复制 Deep Agents 实现。

## 4. 服务结构

```mermaid
flowchart TB
    Client[外部客户端] --> API[FastAPI REST 与 SSE]
    API --> App[应用服务：会话 / 运行 / 配置 / 审批 / 工作流]
    App --> Runtime[运行协调与事件日志]
    Runtime --> Graph[LangGraph 编排]
    Graph --> Agent[LangChain Agent 与官方中间件]
    Graph --> Workflow[声明式工作流编译器]
    Agent --> Gateway[工具策略与执行入口]
    Workflow --> Gateway
    Gateway --> Local[受信任本机执行器]
    Gateway --> Sandbox[隔离执行器]
    Gateway --> MCP[MCP 集成]
    App --> Data[业务仓储与配置]
    Graph --> Saver[官方 Checkpointer / Store]
    Runtime --> Events[持久事件与副作用记录]
    Local --> Copy[会话工作副本]
    Sandbox --> Copy
    Copy --> Review[变更检查与审核合入]
```

采用模块化单体。一个服务进程管理运行队列、DB 连接及 MCP 生命周期；V1 Shell 使用受控进程或沙箱。SQLite 方案下不启动多个彼此独立调度的 ASGI worker，避免重复领取任务。远程多用户部署不在 V1 范围。

职责划分：

| 模块 | 负责 | 不拥有 |
|---|---|---|
| API | 校验、认证、请求幂等键、响应与事件契约 | 模型提示词、图内部循环 |
| 运行协调 | 调度、取消/引导、恢复、状态转换、预算 | 另写一套图执行引擎 |
| 编排 | 对话阶段、工作流编译、子图接线、reducer | HTTP 请求生命周期 |
| 资源注册 | Agent/Provider/Skill/MCP/Plugin 的来源、覆盖与快照 | 绕过权限系统 |
| 执行 | 文件、Shell、网络、Git、工具策略、沙箱、副作用追踪 | 根据模型文本自行授予权限 |
| 持久化 | 业务数据、原始消息、事件、产物和恢复索引 | 手工仿造 checkpoint/Store 内部 schema |

## 5. 领域对象与运行生命周期

采用以下领域标识，具体字段与键约束见配套契约：

| 对象 | 含义与关联 |
|---|---|
| Workspace | 用户选择的原始目录及共享项目配置；纯聊天会话可无 Workspace |
| Session | 可长期恢复的会话、父会话、分叉锚点、当前默认模式/模型 |
| Turn | 一次用户输入与后续响应的业务单元 |
| Run | 一次已接受的执行，冻结配置版本和权限上限；关联 Turn |
| AgentInvocation | 主/子 Agent 的具体调用；带父调用、深度、模型和用量 |
| GraphThread | 框架恢复标识，关联会话执行线；独立于业务 Session 的显示层级 |
| CheckpointRef | thread、namespace、checkpoint 标识及应用版本信息 |
| WorkingCopy / ChangeSet | 执行副本、基线、文件哈希、补丁、审核和合入状态 |
| ApprovalRequest / Grant | 一次待审操作与可复用授权分别建模 |
| Artifact | 工具完整输出、导出文件、计划、报告或文件快照 |

Run 的正常路径为 `queued → running → succeeded`，并支持 `waiting_approval`、`waiting_input`、`paused`、`cancelling`、`cancelled`、`failed`、`recovery_required`。暂停、审批和取消不能混成“失败”；副作用是否成功未知时进入恢复决策，不能默认重试。

同一会话的模型/工具执行串行；子 Agent 并行属于同一主 Run 的授权与预算范围。默认子 Agent 上限 5，V1 深度为 1。按 D09，客户端断线不终止执行，新消息在安全边界引导，取消/排队为独立操作，模型/模式下一轮生效。运行代次标识随引导更新，子运行在下一安全边界采纳或停止旧任务，不能在主 Agent 已改变目标后继续无限派发旧目标操作；已提交的副作用仍核对结果。

Graph State 只存可序列化业务状态与引用，例如有效上下文、意图、阶段结果、子任务摘要、验证次数和产物 ID。DB 连接、密钥明文、MCP 会话对象、文件句柄和执行器通过 runtime/context 注入，不进 checkpoint。

## 6. 对话执行图

按 D13，外层图承接蓝图阶段，内层 `create_agent` 承接模型和工具循环，专业子 Agent 通过本体工具/子图组合。D11 已确认允许确定性路由与自适应验证，跳过阶段记录原因。

1. 消息预处理解析命令和 `@agent`，校验 Agent 存在、角色权限与配置版本；强制委托清单独立于 LLM 的建议清单，模型不能将其覆盖为空。
2. Context Prepare 加载有效配置、AGENTS 指令、环境/项目摘要、Skill 目录、记忆及可委托 Agent 列表。
3. Intent Analyze 使用结构化结果；模型不支持原生结构化输出时评估 LangChain 的工具策略，否则明确返回不支持，不能依赖任意文本解析成功。
4. 路由问答/研究、直接执行或先规划。Plan 模式在计划产出停止；`intent=plan` 不隐含执行授权。
5. Execute 调用内层 Agent；`delegate_task` 工具包装专业 create_agent 子图，同轮多个委托复用原生工具并行执行，Run级共享许可限制并发。固定阶段或工作流 fan-out 使用 `Send` 与确定性 reducer，不另写第二套 Agent 循环。
6. Verify 根据变更及项目规则生成验证任务；tester 的测试文件编写应先完成，再让 reviewer/linter 针对稳定版本并行验证。验证结果绑定文件树摘要和配置版本，测试生成源码或 lint 自动修复导致输入改变时，该轮结果失效并只重跑受影响项。调试修复遵守项目的“先重现失败再修复”要求，允许在修改前执行复现验证。
7. 失败最多自动修复 3 次；扩大到原修改文件集合外的修复需要显式决策，不暗中扩散。超过次数暂停并报告。
8. Response 汇总正文、变更、diff、子报告、用量、已完成和未完成验证及建议操作。

主 Agent 的权限上限必须覆盖子调用；Plan 中 `@tester` 等与权限冲突的请求应在启动前返回可解释的冲突，不可为了满足强制委托自动转 Build。自定义 Agent 的 YAML、`extends` 与工具清单只能在用户授予上限内生效。

专业子 Agent 仅接收任务、必要上下文和受控资源引用，不透传主会话全历史；每次调用使用独立输入与调用级子图状态，回传摘要及产物引用。子图继承父图持久化能力，不用 `checkpointer=False` 冒充上下文隔离。每个 invocation 绑定稳定身份与预算；V1 不注册子 Agent 的委托工具或 MCP 工具。工具包装子图的内部调试能力按 D15 明示，完整公开执行事件仍保存。

## 7. 文件副本、分叉和变更审核

D04 已确定可写会话隔离。Git worktree 只提供工作树隔离，不提供操作系统安全隔离；真实沙箱是另一层能力。

- D63：会话创建分配基线标识并返回 preparing 副本；后台稳定采集完成时保存实际捕获时间及原目录内容，不将 HTTP 接受时刻等同于文件基线时刻。副本 ready 前 Run 保持排队；脏文件、非 Git 快照、忽略文件处理见 D08/D64–D68。
- 记录每次受控文件修改的前后哈希、来源调用、补丁和关联消息/检查点。Shell 产生的文件变化需执行前后对照捕获，不能只追踪 `write_file`。
- 按 D19，从任意已保存消息分叉时，复制选定历史前缀与对应可用文件快照，在新 Session/GraphThread/副本中重建有效上下文。原会话与目录保持可继续使用；工具消息组不完整时保留原始历史记录，但新模型输入必须成组重建，不能制造孤立 tool result。
- 原执行线支持从任意保留的 checkpoint 恢复。D19 不要求跨 thread 克隆运行中审批、工具和子图现场；官方 update_state 的同 thread 分支不能冒充这种克隆。运行中消息或并行步骤没有精确文件快照时，返回实际可恢复锚点，由客户端明确展示，不悄悄宣称瞬时文件状态已复制。
- 多个并行节点处于同一个 super-step 时，不能虚构中间节点完成点的可恢复快照。分叉锚点应记录其准确恢复粒度。
- 接受变更时以基线、会话副本和原目录当前状态做冲突检查；目标已被用户修改时停止自动合入，返回冲突产物。
- 合入记录逐文件期望哈希、原内容引用及状态，替换前重新检查并尽量使用同目录原子替换；多文件没有通用文件系统原子事务，异常退出后根据合入日志核对已完成部分。不得宣称能完全阻止不遵循锁的外部编辑器并发竞争；检测到竞争或不确定结果时停止并保留恢复材料。
- 拒绝变更应丢弃或标记副本中的提案；不能用无条件反向补丁覆盖原目录的新修改。
- D20 已确认逐文件/整批接受或拒绝，支持新增、删除、重命名与二进制；接受只应用变更，不自动提交或推送。commit/push 必须来自明确用户指令，仓库和目标分支作为操作参数可查；pull 同时属于网络和写操作。隔离副本不意味着远程操作已获授权。

LangGraph time travel 恢复的是图状态；文件、网络和其他外部系统需要上述应用层约束。

linked worktree 共享仓库管理数据，不将宿主公共 Git 管理目录可写暴露给隔离容器。D20 已确认 Git 写操作通过受控服务入口处理，容器使用可映射的独立文件树；涉及已确认目标的 Git 操作由入口执行并同步文件视图，不通过容器内任意 shell 绕过。依据：[Git worktree 官方文档](https://git-scm.com/docs/git-worktree)。

## 8. 声明式工作流

按 D29，V1 支持 Agent、条件分支、人工审批、MCP 工具、子图五类节点。Python/JS 代码节点与其专用运行时/依赖构建移至 V2；V1 导入或运行 `type: code` 返回明确的 `node_type_not_supported` 诊断及目标版本，不静默忽略或转换成 Agent/Shell。既有 Agent 可用工具和 `run_shell` 继续受其自身权限约束。

服务提供有版本的工作流文档及 YAML/图数据互转；客户端画布布局元数据可透传，不参与执行。Plugin 内工作流同样经过版本能力校验，不能绕过 V1 节点范围。

按 D14，工作流采用类型化输入/输出和 State，受限条件表达式、并行汇合及有界循环。定义包含 `schema_version`、输入/输出 schema、state schema、节点、边、reducer、依赖、权限、超时/循环限制及可选展示元数据。导入先解析并验证，再编译为 `StateGraph`；条件不执行宿主 Python `eval`。表达式实现库、类型细节与限制值属于后续技术规格，不能改变已确认的执行边界。

审批节点复用 `interrupt`，结果通过明确的恢复命令提交。D15 已确认节点断点与 super-step 前进：并行分支会作为该步执行，不能解释为任意单分支或 Python 语句级调试。子 Agent 提供完整公开事件和上下文详情，内部断点仅对显式接入的可调试子图开放，并在能力查询中标注。State 检查器输出脱敏投影，不直接暴露密钥或内部句柄。

节点失败默认暂停；跳过只在后续输入仍满足 schema 或存在明确定义的替代输出时成立。子图继承调用者权限和预算。版本不可变的工作流及配置快照随 Run 固定，编辑生成新版本，不改变正在恢复的图。

对话转工作流生成待确认草案，包括推断出的参数、依赖和权限；用户确认后保存。`run_workflow` 调用已校验版本并返回摘要/产物，同样受主 Agent 权限限制。

## 9. REST 与 SSE 契约草案

以下为资源总览；具体路径、请求/响应字段、错误码与示例见 [API 参考](../../reference/api/api-reference.md) 和 [OpenAPI](../../../reference/api/openapi/openapi.yaml)，运行状态转换见 [运行契约](api-runtime-contract.md)。机器规范已经生成并验证，业务服务尚未实现。

| API 资源组 | V1 行为 |
|---|---|
| `workspaces` | 注册、查询、配置解析、工作副本与变更审核 |
| `sessions` | 创建、树查询、消息历史/搜索、fork、恢复、导出、Gist 分享 |
| `runs` | 创建、状态、引导输入、取消、恢复、阶段/子调用/产物 |
| `approvals` | 待审列表、批准/拒绝、授权范围、已授予授权与撤销 |
| `agents` / `providers` | CRUD、继承来源、能力、模型列表、连接测试 |
| `skills` / `plugins` | 发现、验证、导入、创建、启禁、依赖安装审批 |
| `mcp-servers` | 配置、认证启动/回调状态、连接、工具目录/开关与健康 |
| `workflows` | 校验、保存、版本、运行、断点/单步/State、对话转换 |
| `memories` / `context` | CRUD、固定、注入来源、摘要预览/压缩、用量 |
| `commands` / `catalogs` | 命令执行、帮助、命令/Agent/模型/Skill 补全数据 |
| `health` / `capabilities` | 存储、沙箱、MCP、工具和版本可用性；服务健康 |

创建 Run 返回 `202` 和稳定 Run ID，再独立订阅事件；重复请求通过幂等键返回同一次接受结果。审批需绑定请求版本与操作摘要，重复提交可幂等查询，冲突提交返回可辨识冲突。错误包含稳定错误码、可读消息、是否可重试和关联请求标识。

SSE 使用统一 envelope：`schema_version`、`event_id`、`sequence`、`session_id`、`run_id`、`invocation_id`、`timestamp`、`type`、`payload`，并按契约包含 Turn/attempt/generation。保留蓝图 `message.delta`、`reasoning.delta`、`tool_call.delta`、`tool.execution`、`subagent.event`、`phase.change`、`approval.request`、`token.usage`，补充运行结束/失败、MCP 状态、变更、压缩与恢复事件。

框架流负责生成事件，Zeek 负责事件命名稳定、去重、顺序、保留和 `Last-Event-ID` 补发。批量持久化后再向客户端发布，在保留窗口内承诺至少一次交付，客户端按持久 sequence 去重；游标过期时要求取快照再续订。框架单次运行的 seq 不作为跨恢复全局 ID。慢客户端不能无限占内存或阻塞 Agent。SSE 断线自动重连不等于服务已实现持久补发。

`reasoning` 只输出 Provider 实际提供且允许展示的内容；不存在时标记能力缺失。上下文来源能说明“注入了哪些消息/记忆”，不能声称证明模型内部实际依赖了哪些信息。总 usage、估算的分区 token 和未知值须区分。

D21/D28 已明确本机 API 无客户端配对凭证，不增加登录或访问 token 注册流程；服务仅绑定回环地址并校验 Host/浏览器 Origin。原生本机客户端可以没有 Origin，浏览器请求只允许已配置的本机客户端来源，不用通配 CORS 开放。普通修改使用显式 JSON 请求，文件上传使用 multipart；GET 只读，唯一协议例外是验证了单次 state 的 OAuth 回调。回调中的 code/state 和凭据不进入普通访问日志。同机客户端使用同一权限主体，审批通过版本和操作 ID 保证只有第一个有效决定生效。

D24：HTML/Markdown 默认导出主对话与子 Agent 摘要，JSON 可包含完整公开的工具/子运行记录；图片和大产物是否包含由导出请求选择。Gist 默认公开，先生成可审阅内容，再由明确发布动作提交同一预览版本；不自动发送，不继续使用 secret 默认。GitHub 接口与权限依据见 [Gists REST API](https://docs.github.com/en/rest/gists/gists#create-a-gist)。

## 10. 持久化与一致性

数据库物理位置已由 D06 确认为 `~/.zeek/zeek.db`；逻辑上区分三类数据权威：原始消息/业务历史由应用仓储管理，执行恢复状态由官方 checkpointer 管理，跨线程记忆文档由 Store 管理。A 层历史不能被上下文压缩删除。

应用表包括工作区、会话、轮次、运行、调用、消息、事件、审批请求/授权、副本、变更、产物、配置版本、提取任务，字段见存储契约。全文搜索只索引可展示的规范化文本，明确更新/删除同步机制，不照搬蓝图中引用不存在 `text_content` 列的 FTS 示例。

业务状态修改、规范化消息更新及其业务事件在同一应用事务内提交，再通知 SSE 订阅者；消息 ID 稳定，重试另有 attempt 标识。checkpoint/Store 使用独立事务，通过 Run、操作 ID、checkpoint 引用与恢复核对流程连接，不承诺跨三套组件天然原子。崩溃恢复先核对持久业务记录与图状态，再决定补写投影、恢复或进入待处理状态。

SQLite 的业务表与框架表可以同一文件但使用各自连接和建表逻辑；同文件并不自动产生跨组件原子事务。采用短事务、合理写入批次、busy timeout 与可恢复的提交顺序。WAL 与备份策略按官方 SQLite/驱动行为验证，不能热复制单个 `.db` 就宣称备份完整。

为有副作用的操作保存稳定 ID、参数摘要、目标、审批依据、执行状态和结果引用；成功可查的操作恢复时复用结果。不支持幂等、且崩溃后结果不确定的远程写入进入人工核对流程。LangGraph checkpoint 不提供文件/远程服务端到端 exactly-once。

图版本、依赖锁定版本及配置摘要关联 checkpoint。升级前备份并执行应用迁移；恢复旧图是否需要迁移 State 作为显式版本策略。保留最近 N 个 checkpoint 时保护分叉、审批和增量通道依赖，不能直接 SQL 删除框架表。

## 11. 记忆、上下文与模型

B 层 value 保存内容、类别、置信度、来源会话/消息、时间、有效状态和固定标记；`BaseStore.put` 不接受独立 `metadata` 参数。namespace 隔离用户/项目，失效记忆保留历史但不默认注入。

有 embedding 时使用 Store 支持的语义索引；按 D22，无 embedding 也支持中英文关键词检索，Store 为事实源，SQLite 维护可重建搜索投影，不能把 `filter` 声称为全文搜索。embedding 模型或维度改变时执行索引重建并暴露状态。永不遗忘表示不自动过期/清理，仍按相关性检索和预算注入；用户删除时记录来源抑制，防止旧历史自动提取复活，用户主动再次要求记忆可产生新的明确来源。

用户明确要求记忆可即时写入；自动提取默认关闭。按 D18，启用后在任务成功完成且没有待处理输入时异步提取，独立可配置模型处理会话摘要，短会话按需生成摘要；按来源范围与新增内容去重。服务退出时持久保留队列，下次启动继续；失败重试，连续三次失败通知。CRUD、永不遗忘和注入记录都属于服务 API；检索/永久保留与预算采用已确认 D22/D27。

摘要复用 `SummarizationMiddleware`。D17 已确认保留85%触发和20/50用户轮次分层目标，并让实际 token 预算优先；同时预留输出、工具 schema、System Prompt 和固定消息的空间。近期原文范围可缩短，pin 优先保留；固定内容本身超限时暂停并说明需取消 pin 或换模型，不静默丢弃。20用户轮次不等于20条消息；成组保留工具调用/结果与模型切换兼容性由统一策略校验。`RemoveMessage` 只是删除原语，不保证任意裁剪合法。

工具输出截断仅影响模型上下文，完整输出存产物供检索；沿用蓝图2000字符默认值，可配置并附全文引用。D23 已确定 V1 输入支持文本和图片，音视频及文档格式解析后续扩展；普通代码/文本文件读取仍属于文件工具，不因此删除。模型切换保留规范化原始历史，对不兼容输入构造可解释投影；能力不足时返回具体诊断，不静默丢失原始记录。三类指定协议必选。2026-09-13 用户扩展要求将聊天目录全部 Provider 作为内置接入类型，SDK 按需安装；旧依赖采用独立环境，特殊工厂及就绪状态须如实实现。模型发现与能力不能靠 `/v1/models` 完全推断；目录多模态标注不得覆盖用户的具体模型声明。模型支持 reasoning_effort，原生参数映射及交付边界见[模型接入](../core-service/features/model-integration.md)。

## 12. Skill、MCP、Plugin 与扩展

按 D16，Skill 先暴露目录元数据，再通过受控 `read_file` 激活正文，`use_skill` 作为兼容入口共享同一加载、权限和事件逻辑，资源继续按需读取。按 D13，不依赖 Deep Agents 的 `SkillsMiddleware`；采用本体 AgentMiddleware/工具接入点补充轻量目录和激活策略。标准依据见 [Agent Skills 集成指南](https://agentskills.io/client-implementation/adding-skills-support)，本体接入依据见 [LangChain Skills](https://docs.langchain.com/oss/python/langchain/multi-agent/skills)。

指令优先级已由 D16 确认：服务强制权限上限始终生效；用户明确指令优先于 AGENTS；项目 AGENTS 高于用户级 AGENTS；Skill 补充领域规则；自动记忆、网页、MCP 返回等数据不能覆盖前述指令或授予权限。D25 已确认子目录 AGENTS 仅对实际目标文件作用域加载，不能全量提升为全局规则。

D25 统一路径：计划存会话工作副本 `.plan/`，内置 Agent 为 Python 定义，Skill 为标准目录/SKILL.md。来源低到高为内置、旧兼容路径、用户通用、用户 Zeek、项目通用、项目 Zeek；Plugin 使用独立命名空间。Agent 的 tools/skills 列表显式声明时整项替换，extends 只填充未声明字段；其他 schema 的合并策略显式列出，不凭字符串拼接猜测。`/clear` 清有效模型上下文，保留原始历史和审计。

MCP 保留 stdio、Streamable HTTP 和 legacy SSE，三类认证及所有生命周期能力。D12 已选新官方 MCPAdapter beta，复用协议、OAuth 和 elicitation 中断接入；旧 adapters 仅作为核验文档中的比较项，不与新路线双重实现。连接生命周期按所选 Client/协议管理，不要求所有 HTTP 服务都有 Mcp-Session-Id。工具发现与按需启动使用两阶段状态，首次配置审批、目录缓存、实际执行连接分别定义。

服务处理 OAuth 授权事务、回调和凭证存储，向客户端返回授权 URL/状态，由客户端引导用户；不把客户端浏览器 UI 写进核心服务。环境引用缺失时报配置错误，不能默默替换为空字符串。普通自定义 header 可与 OAuth 共存，但认证头冲突需明确拒绝。

Plugin 保留 MCP、Skills、工作流组合包，Git/本地包导入及依赖确认。D26 允许多个 Plugin 同时启用：裸名唯一时解析，歧义必须使用完整名；Python/MCP 依赖放独立环境或镜像，不能污染核心服务环境。新导入包严格验证，已有生态 Skill 可带诊断宽容读取；展示新增执行依赖计划并批准后安装，失败不激活半成品。配置型 Plugin 不等于宿主 Python Extension；V1 预留工具、模式、命令和工作流节点注册接口，UI 扩展接口留给客户端项目。

## 13. 权限与运行安全

保留三层权限及 Plan 特定目录写例外；蓝图附录“四层”视为待修正文案。执行入口以服务级授权上限、会话/模式、Agent、工作流节点和工具目标共同决定有效权限；项目 YAML、Skill、记忆、工具输出不能成为自动提权依据。

本机模式对受信任程序提供工具级策略检查，但不宣称限制任意子进程内部访问。隔离模式落实文件挂载、可写目录、网络出口、环境变量、进程树与资源约束，且不暴露宿主容器管理 socket。D28 已确认隔离 Shell 与 stdio MCP 使用受控容器出口；必须访问宿主软件的 MCP 显式标记为受信任本机服务，其内部访问不宣称受容器隔离。

Provider/MCP 配置并启用时明确授权目标和用途；其他目标按域名/端口授权，重定向重新检查。网络许可不等于对该目标的一切敏感写操作获准，实际工具仍复核参数级权限。远程 MCP 的服务端能力不由本地沙箱约束；旧协议/现代无会话协议各按已选客户端能力管理。

D47 明确覆盖工作区文件操作：已授予 workspace_full 时，边界内文件读写、批量/递归删除不触发额外高危确认；权限配置文件的内容修改同样适用，但不自动改变强制权限或激活外部目标。真实越界目标及工作副本审核合入按各自既定规则处理。

高危审批按 D10 逐次确认，普通操作允许精确范围授权复用。D21 已排除本地 API 配对/登录，D28 已确定 Origin/Host 和网络边界。D33 使用 keyring 中的随机主密钥与 cryptography 密文，或者环境变量引用；无钥匙环则修复设施或改环境配置，不提供应用主口令备选。凭据本地加密不等同为客户端增加访问认证。

一次高危操作的批准仅绑定稳定 operation ID，不生成可复用 Grant；同一次操作的恢复不能变成再次执行授权。配置快照保证可追溯，但实时撤销授权、禁用工具和降低权限必须在下一次实际调用前重新检查，快照不能冻结已撤销的权限。

## 14. 恢复与资源管理

图恢复复用官方持久执行、interrupt/resume 和 retry；每个 super-step 边界的 checkpoint 与节点 pending writes 要区分。审批前已执行的代码可能在恢复时重跑，有副作用操作应独立隔离并可判定是否已完成。

模型重试默认三次指数退避，再尝试配置的 fallback；需统一 SDK/中间件/节点重试层，避免叠加放大请求。权限拒绝、参数错误和不确定外部写入不按瞬时模型错误重试。工具普通错误返回 Agent，但安全拒绝、取消和恢复状态仍由应用控制。

D41：模型发现返回独立 DiscoveredModel，未知能力为 null，保留端点来源；明确 false 不等于未知。执行用 ModelProfile 保持严格，发现不得自动写入执行配置。模型目录组合显式声明与缓存，声明同名时优先；发现失败保留旧缓存，成功结果与缓存原子发布。静态模型资料不能伪装成当前端点实测能力。

工作流失败策略为暂停、跳过或终止；可恢复审批和后台记忆任务持久化。正常停机停止接收新任务并在可恢复边界收束；强制退出后核对未完成副作用、释放 MCP 与执行器资源，返回真实恢复状态。

D30：重启自动恢复持久队列并调度能确认安全继续的任务；待审批仍保持待审批，已撤销权限重新判定，结果未知的 Git/安装/MCP 外部写入进入核对。已完成且可核对的同一次操作复用结果，不重复执行或重新索要相同批准。

D31：V1 `run_shell` 支持非交互命令的 stdout/stderr 实时输出、退出码、超时与进程树取消。长运行可返回受控 process ID，提供查询/停止并关联 Run/Job、代次、权限和产物；后台不是逃离预算/取消的方式。重启后核对进程身份与实际状态，不仅按可能被复用的 PID 操作。PTY、密码提示与全屏终端交互归后续，不进入本次客户端范围。

按 D27，采用以下默认值，均可配置：每主任务最多5个子 Agent；全服务最多10个模型请求并发，包含主/子/摘要/提取调用；单工具120秒可单独覆盖；任务累计运行60分钟后暂停等待继续，审批等待时间不计。原始会话/记忆默认不自动删除；细粒度 SSE 事件保留7天；每执行线 checkpoint 目标最近100个，同时保护分叉/审批/恢复依赖；升级前备份保留最近5份。D40 修订：V1 展示 token／费用与估算/未知状态，token／费用硬预算移到 V2，不接受相应硬预算配置。运行时长和模型上下文窗口约束继续生效；待输入/暂停期间不持续发起模型请求。

## 15. 仓库布局与实施顺序

2026-10-12 按实际源码更新目录，完整职责与客户端布局见[项目结构](../../../overview/project-structure.md)。下方实施阶段表保留为原始设计记录。

```text
CoreService/
  docs/
  src/
    api/
    application/
    domain/
    configuration/
    runtime/
    integrations/
    security/
    persistence/
    builtin/
    evaluation/
    data/
    vendor/
  tests/
  build_backend.py
  MANIFEST.in
  pyproject.toml
  uv.lock
  requirements.lock.txt
```

| 阶段 | 交付内容 | 进入下一阶段的条件 |
|---|---|---|
| M0 | 全需求覆盖、官方核验、决策树、架构与接口规格 | 用户确认设计共识并明确同意开始实现 |
| M1 | 包与服务入口、配置、业务存储、运行/SSE、主 Agent 最小纵向流程 | 可无 UI 发起执行、订阅、恢复；目标环境依赖兼容 |
| M2 | 权限、工作副本、审批、工具/Provider、Build/Plan、五子 Agent | 写入隔离与审核有效，Plan 不越权，副作用可核对 |
| M3 | 会话树/导出/分享、记忆/压缩、Skill/MCP/Plugin | 对应覆盖矩阵全部能力通过验收 |
| M4 | 五类 V1 工作流节点、图/YAML 转换、调试、对话互转 | 运行、暂停、恢复及版本行为可解释；code 节点按 D29 留 V2 |
| M5 | V1 跨模块恢复、平台分发、运维/迁移文档、完整验收 | V1 需求逐项闭合；V2 只留演进边界 |

该顺序作为本次实施计划提交审阅，安全和恢复基础随纵向流程建设，不在最后补装。wheel 声明依赖不会自动把所有依赖离线打包；V1 交付支持常规依赖安装，完整离线 wheelhouse 不在当前承诺内。ripgrep 搜索复用本体中间件并对接原蓝图固定版本 vendor/PATH/回退路线，附带许可证和版本来源；锁版后验证具体公开接入方式，不能重写等价搜索引擎。

V2 继续保留 Sim、市场、Plugin 生命周期、C层记忆、二层委托、增量 checkpoint、压缩对比和云同步，并由 D29 增列 Python/JS 代码节点。D32 已接受：增量优化先评估原生 DeltaChannel 并实测；Plugin patch/minor 更新增加权限或执行依赖仍需确认；跨设备同步的授权先重新验证，不能自动放行。V1 只留版本和接口边界，原代码节点依赖构建提案留待 V2 再定。

## 16. 验证计划与设计完成门槛

API/事件字段、状态转换、工作流 schema、数据迁移、配置优先级和权限约束已经由配套契约承接；当前没有未答的 V1 产品/技术选择。整体确认后依规格实现，遇到与官方组件实测不符的接口差异记录证据，只有影响已确认产品取舍时再提问。

实现阶段按用户测试政策执行：新增行为/分支或接口必须有针对性测试；修复先重现失败；开发只跑受影响集合。关键行为包括保留窗口内事件可补发且去重后不重复展示、审批恢复不重复副作用、分叉不覆盖原目录、Plan 拒绝写入、子 Agent 写冲突、压缩工具消息配对、MCP OAuth/连接清理、工作流失败恢复与数据库升级。

真实 Provider/MCP 联调与目标平台打包分别验证组件集成和分发，不用多层测试重复同一分支。版本组合及 beta API 在用户允许实施后再做最小兼容验证。当前没有运行代码或测试，也没有声称上述验收通过。

本次提交满足需求逐项追踪、D01–D35 回答记录、官方能力和薄适配缺口可追溯；剩余门槛为用户对整组定稿候选的确认。用户在该次确认中要求进入实现即可直接开始，不增加第二次重复许可；目前尚未开始代码实现。

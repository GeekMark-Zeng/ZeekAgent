---
status: current
reviewed: 2026-12-12
---

# CoreService 模块职责与通信标准

CoreService 在一个 Python 包、一个服务和现有构建体系内，按八个功能模块和一层公共契约组织。模块通过显式的公开接口协作，内部实现归所属模块维护。会话与 Workflow 仍共用 `create_zeek_agent`，没有增加模型阶段、网络通信层或独立发版机制。

模块定义和允许依赖由 [module-boundaries.toml](../../../CoreService/module-boundaries.toml) 维护。代码位于 `CoreService/src/modules/`，已有持久化领域类型继续放在 `src/domain/`。原方案保留在[历史设计](../../archive/design/architecture/core-service-modules-plan-2026-10-29.md)。

本文是当前服务端模块和通信方式的主索引。下列目录、依赖和调用链均按当前源码核对；功能细节分别由[执行实现](../../implementation/core-service/single-execution.md)、[上下文](../../implementation/core-service/context-compression.md)、[工具合同](../../implementation/core-service/tool-contracts.md)和[存储恢复](../../implementation/core-service/storage-and-recovery.md)维护。模块是同一服务内的逻辑边界，不是独立进程、独立数据库或独立发布包。

## 源码地图

`CoreService/src/` 由 Setuptools 映射为逻辑 Python 包 `zeekagent`；磁盘上没有额外的 `src/zeekagent/` 层。以下路径相对仓库根目录：

```text
CoreService/
├── src/
│   ├── modules/
│   │   ├── service/             HTTP/SSE、服务装配、后台运行和维护
│   │   ├── hyperagent/         跨工作区意图、分派计划与验收归属
│   │   ├── agent/               主任务、Workflow、动态子任务与质量门禁
│   │   ├── context/             模型输入、历史投影、压缩与窗口查询
│   │   ├── memory/              长期事实、检索、提取与语义索引业务
│   │   ├── execution/           准入、实时授权、操作、审批与执行观测
│   │   ├── capabilities/
│   │   │   ├── models/         模型 SDK、Embedding 与供应商适配
│   │   │   ├── browser/        固定快照浏览器执行
│   │   │   ├── mcp/            通用 MCP 与受控传输
│   │   │   ├── web/            网页、搜索与受限网络适配
│   │   │   ├── files/          文件、Git 与稳定捕获
│   │   │   └── processes/      原生隔离、容器与进程生命周期
│   │   ├── storage/            数据库、仓储、事件、检查点与字节存储
│   │   └── contracts/          跨模块值类型、协议与受限访问视图
│   ├── domain/                 公共领域模型、序列化与纯校验规则
│   ├── builtin/                内置 Agent、提示词、Skill 与浏览器资源
│   ├── data/                   Provider 清单与 SDK 锁
│   ├── vendor/                 随包原生工具、来源与许可
│   ├── evaluation/             评测输入、检查和结果接口
│   ├── config.py               启动配置模型与本地传输边界校验
│   ├── cli.py                  独立服务命令入口
│   ├── database_cli.py         显式离线数据库维护入口
│   ├── sandbox_cli.py          隔离命令宿主入口
│   ├── provider_runtime_cli.py SDK 运行时管理入口
│   └── __init__.py             包版本与公开 create_zeek_agent 入口
├── module-boundaries.toml      顶层依赖白名单与定向测试入口
├── storage-adapters.json       存量直接存储适配清单
└── tools/
    ├── module_boundaries.py    静态边界检查
    └── test_module.py          模块基线测试选择
```

每个业务模块内部按需要包含 `api/`、`internal/application/`、`internal/runtime/`、`internal/configuration/`、`internal/integrations/` 和 `internal/persistence/`，不是要求每个模块都创建相同目录。`capabilities` 的公开入口在六个子模块各自的 `api/`，不存在统一的 `capabilities/api/`。当前调用方端口文件为 `hyperagent/ports.py`、`context/ports.py` 和 `execution/ports.py`。共享协议位于 `contracts/api/`，记忆只读协议位于 `memory/api/read.py`。

## 总体结构

| 模块 | 作用 | 公开边界 | 主要内部实现 |
| --- | --- | --- | --- |
| `hyperagent` | 组织跨工作区委托 | 工作区选择、分派计划、指令与验收归属 | 约束计划、关联原始要求、投影已确认的分工 |
| `agent` | 推进任务、自主决策、动态协作和最终交付 | 完整 Agent 图、运行与任务控制 | 图节点、调度、任务工具装配、验证与交付 |
| `context` | 组装当前模型所需的信息 | 上下文组装、窗口说明、摘要与历史投影 | 输入选择、压缩、来源追踪、只读记忆注入 |
| `memory` | 管理跨会话长期事实 | 检索、显式修改、自动提取和索引业务 | 作用域、事实替代、去重、来源与失效规则 |
| `execution` | 核对调用权限并控制执行效果 | 权限策略、审批、操作、进程和调用观测 | 冻结配置、实时授权、资源归属、取消与恢复控制 |
| `capabilities` | 适配具体工具、供应商和操作系统 | 模型、浏览器、MCP、网页、文件及进程接口 | SDK 适配、受限文件访问、原生与容器后端 |
| `storage` | 保存和读取持久事实 | 仓储、事务、事件、检查点、快照与产物接口 | 数据表、数据库连接、写入日志和引用保留 |
| `service` | 接入外部请求并装配服务 | HTTP/SSE、`create_app` 与进程内运行时 | 路由、生命周期、管理入口、后台任务托管 |
| `contracts` | 提供模块共同使用的值和端口 | 严格类型、受限访问协议和共享观测值 | 无业务服务实例、无数据库或外部连接 |

各模块使用 `api/` 声明可被其他模块导入的接口，`internal/` 保存实现。`ports.py` 描述调用方所需的窄接口。服务由 [RuntimeAssembly](../../../CoreService/src/modules/service/internal/runtime/assembly.py) 装配，[bootstrap.py](../../../CoreService/src/modules/service/bootstrap.py) 仅适配 HTTP 服务所需的生命周期和路由。部分模块内部仍按 `runtime`、`application`、`configuration` 等职责分组，这些名称不再是顶层跨模块入口。

公开接口使用显式导入和导出，保持已有对象、函数和框架类型的身份；没有通配符服务容器、动态代理导入或第二套业务实现。模型输入、图节点名称、检查点坐标、操作逻辑键、数据库格式和 HTTP/SSE 契约沿用原规则。

## 各模块的作用、职责和边界

### HyperAgent 跨工作区协调

**职责。** [工作区目录](../../../CoreService/src/modules/hyperagent/api/directory.py)与[候选选择](../../../CoreService/src/modules/hyperagent/api/targets.py)解析派工对象。[计划](../../../CoreService/src/modules/hyperagent/api/plans.py)和[本地验收归属](../../../CoreService/src/modules/hyperagent/api/local_acceptance.py)将原始要求关联到实际工单，保留需要跨工作区共同判断的条件。用户对话、目标、工单和具体一次运行分别持有自己的身份。

**边界。** [协调端口](../../../CoreService/src/modules/hyperagent/ports.py)描述目录、设置、队列、通知和目标日志所需的操作。[WorkspaceDispatch](../../../CoreService/src/modules/service/internal/application/hyper_dispatch.py)把协调请求交给工作区侧的执行路径。工作区执行与普通会话共用运行容量和权限检查。分派计划不能代替工作区授权，也不能将某一轮的执行结果当作另一轮的证据。

**交付。** 阶段成果、阻塞和结束汇报取自当前工单的执行记录。普通委托在工单结束后汇总结果。用户要求验证、Goal 独立复核、交接和恢复核对仍执行各自的判定规则。最终通知的去重、工单归属和浏览器清理可通过[双目标满载回放](../../../CoreService/tests/runtime/test_hyperagent_saturation.py)核对。

### Agent 编排

**位置。** `CoreService/src/modules/agent/`；任务与工作流业务在 `internal/application/`，完整图、子任务调度、工具装配与验证在 `internal/runtime/`。Workflow 属于本模块，没有第二个独立工作流执行内核。

**作用。** 负责完整任务推进，将主 Agent 的自主决策与可验证的最终交付连接起来。

**职责。** 管理会话与 Workflow 共用执行图、策略选择、动态子任务合同与依赖、并行调度、引导与取消、验证调度、修复或重新设计，以及最终交付授权。

**输入与输出。** 输入是已准入任务、冻结配置、运行身份和用户补充；输出是任务状态、协作请求、工具请求及带验收依据和限制的交付结果。

**公开接口。** [create_zeek_agent](../../../CoreService/src/modules/agent/api/zeek_agent.py)、[运行驱动](../../../CoreService/src/modules/agent/api/driver.py)、[运行管理](../../../CoreService/src/modules/agent/api/runs.py)。子任务调度由模块内部的 [AgentTaskScheduler](../../../CoreService/src/modules/agent/internal/runtime/agent_task_scheduler.py) 管理。包根的 `zeekagent.create_zeek_agent` 保持可用。

**边界。** 编排决定目标和策略；可信准入、实时授权与效果结算由执行和存储接口承担。编排中的工具适配代码负责连接任务上下文与执行器，不能因模型的角色说明、成功文字或重试请求直接扩大权限。具体 SDK 和操作系统实现由能力模块维护。

[GraphIteration](../../../CoreService/src/modules/agent/internal/runtime/graph_iteration.py)为普通任务与 Workflow 提供同一套启动、事件消费、等待、取消与结算流程。两种入口各自核对身份和版本，再由同一执行周期读取检查点并记录推进结果。继续执行时，[待继续队列](../../../CoreService/src/modules/storage/internal/persistence/continuation_queue.py)保留原运行、代次和派发身份，旧执行器不能消费新轮次的继续请求。

首轮启动的内部协作位于 `agent/internal/runtime/intent_preparation.py` 与 `startup_timings.py`。前者通过存储公开的 `RunContextQueries.initial_inputs()` 取得类型化 `InitialRunInputs`：首轮可信输入、约束状态与消息版本；不导入 SQL 或存储表，也不扩展旧事务适配白名单。它只预备可信用户分析，将带输入摘要的候选结果交回 `IntentStage`，由原图节点接纳约束；后者只测量本次执行周期。受控执行的 `open_run_models()` 按需获取后备模型，`ModelObserver` 通过显式一次性诊断回调记录首个执行输入的准备耗时，不反向依赖编排策略。并行、失效与恢复条件见[启动等待](../../implementation/core-service/agent-efficiency.md#启动等待与安全并行准备)，没有新增跨模块业务总线或数据库表。

**独立验证。** 检查准入身份、任务协作、阶段路由、引导、交付门禁以及检查点继续。任务已经产生的文件、命令和外部效果仍使用原回执核对，不通过更换身份重做。

**任务验证策略。** Goal 命令经 `service/internal/application/commands.py` 调用 `agent/api/verification_policy.py`，再通过 `storage/api/verification_policy.py` 的 `VerificationPolicyRepository` 完成事务化策略变更、执行代次围栏和幂等重放。领域策略位于 `domain/verification_policy.py`，AgentTask 仓储统一计算独立审查用量；运行图通过 `task_verification_policy.py` 读取本目标策略，在原 `verification_graph.py` 和模块流水线内执行，不新增模式图、跨模块事件总线或能力权限。客户端消费原 HTTP 命令结果和 Run／任务观测，策略修订与交付阶段在存储写事务上串行化；具体收敛与恢复规则见[任务验证策略](../../implementation/core-service/goal-verification.md)。

### 上下文管理

**位置。** `CoreService/src/modules/context/`；窗口、摘要及历史查询业务在 `internal/application/`，输入装配和模型中间件在 `internal/runtime/`。消费历史的窄接口在 [ports.py](../../../CoreService/src/modules/context/ports.py)。

**作用。** 为每次模型请求提供相关、有来源且与当前任务一致的输入。

**职责。** 组装指导、历史、摘要、工具结果及长期记忆，管理窗口统计、压缩触发、摘要恢复和旧任务引用。实际模型输入和客户端窗口解释沿用同一套规则。

**输入与输出。** 输入是任务与模型信息、历史读取接口、记忆读取接口及摘要调用依赖；输出是消息、来源清单、压缩结果、窗口组成和诊断。

**公开接口。** [ContextAssembler](../../../CoreService/src/modules/context/api/context.py)、[窗口查询](../../../CoreService/src/modules/context/api/context_window.py)、[摘要执行](../../../CoreService/src/modules/context/api/summary_runner.py)和[SummaryEnvironment](../../../CoreService/src/modules/context/api/summary_environment.py)。

**边界。** 上下文收到 `MemoryReadView`，不能通过该对象修改记忆或取得数据库。记忆注入的运行信息由 `RunContextReader` 提供；摘要执行接收明确列出的依赖，不再接收整个 `RunDriver`。召回事实不能变成授权，压缩摘要不能替代操作回执。部分旧上下文持久化适配仍在下文登记范围内。

原生历史、已结束轮次、摘要恢复和压缩来源复核使用 [ContextHistoryQueries](../../../CoreService/src/modules/storage/api/context_history.py) 的范围化查询。精确历史身份和版本读取位于 `storage`，摘要登记及候选读取通过 [context_summaries](../../../CoreService/src/modules/storage/api/context_summaries.py) 保留原子操作；摘要内容、来源适用性、压缩策略和消息投影仍属于 `context`。产物行数投影通过 `ArtifactService.metadata_many` 批量读取类型化元数据，不在 Agent 业务中查询产物表。

窗口初始状态和完整执行包络由 [SessionWindowQueries](../../../CoreService/src/modules/storage/api/session_window.py) 提供类型化只读值，窗口容量、压缩压力和估算解释仍由上下文计算。[RunDeliveryQueries](../../../CoreService/src/modules/storage/api/delivery_context.py) 只返回当前 Run 的原始输入、引导状态、主执行交接及验证事实；是否适用于当前 Workflow 作用域、如何形成最终交付上下文仍由 `RunDeliveryContext` 判断。

**独立验证。** 检查压缩前后需求及来源保留、最新作用域读取、窗口一致性、旧任务恢复，以及摘要调用期间的权限、取消和有限重试。

### 长期记忆

**位置。** `CoreService/src/modules/memory/`；事实、提取、语义索引及导入业务位于 `internal/application/`，公开检索视图在 [memory/api/read.py](../../../CoreService/src/modules/memory/api/read.py)。记忆不是 Agent 对话历史或上下文摘要的别名。

**作用。** 管理跨会话事实与生命周期，供任务按作用域检索。

**职责。** 处理显式记住、版本化修改、事实替代、删除抑制、关键词与语义检索、冻结来源的提取、去重及索引重建的业务判断。

**输入与输出。** 输入是可信作用域、查询、写入依据、期望版本或冻结提取来源；输出是事实、来源与版本、变更结果、检索诊断及提取进度。

**公开接口。** [MemoryService](../../../CoreService/src/modules/memory/api/memories.py)、[MemoryReader / MemoryReadView](../../../CoreService/src/modules/memory/api/read.py)、[自动提取](../../../CoreService/src/modules/memory/api/memory_extraction.py)和[语义检索](../../../CoreService/src/modules/memory/api/semantic_memory.py)。读取视图只转发检索，不缓存成过期事实，也不暴露创建、修改或存储管理方法。

**边界。** 把事实注入本轮输入属于上下文；工具写入仍经过执行准入；权威 Store、写入意图和删除抑制的数据结构由存储维护。现有提取与语义索引中的持久化适配保持原事务和日志顺序，列入存量适配清单。默认检索开启、自动提取关闭，未配置 Embedding 时使用关键词检索。

权威事实的目录、待结算日志、Store 身份与删除抑制读取由 [MemoryFactRepository](../../../CoreService/src/modules/storage/api/memory_facts.py) 封装；`memory` 保留事实修改、替代和检索策略。语义索引通过 [SemanticIndexBackend](../../../CoreService/src/modules/storage/api/semantic_index.py) 使用范围化会话，具体 `AsyncSqliteStore` 连接、初始化和发布日志仅在存储实现内出现。Embedding 选择、授权、查询向量复用、命名空间和重建期间的配置复核保留原位置；可重建索引不能变成事实权威。

语义索引后端和模型配置读取回调由 `RuntimeAssembly` 显式提供，索引策略不再从 Provider 服务取 `.database`。读取回调每次重新加载当前配置，保留原错误和重建期间的实时复核，不缓存成过期授权。历史记录的公开值入口仅导出 `ContextRecord`，接收原始连接的读取和 hydration 原语留在存储内部。

**独立验证。** 检查作用域隔离、替代与版本冲突、删除后不复活、提取来源、检索开关，以及跨 Store 中断后继续结算原变更。

### 受控执行

**位置。** `CoreService/src/modules/execution/`；权限、审批、操作、进程和凭据等服务在 `internal/application/`，冻结配置在 `internal/configuration/`，模型门控、工具校验、执行观测和恢复原语在 `internal/runtime/`。

**作用。** 把请求转换为具有实时权限、明确归属和可核对效果的执行。

**职责。** 维护权限判断、配置与能力准入、审批及提问、精确文件归属核对、模型与工具观测、取消、单次调用超时、原有限重试和未知效果对账。

**输入与输出。** 输入是类型化请求、服务产生的运行身份、已核对的资源及权限事实；输出是结果、证据引用、操作回执、明确错误或原生控制信号。

**公开接口。** [权限策略](../../../CoreService/src/modules/execution/api/permissions.py)、[操作服务](../../../CoreService/src/modules/execution/api/operations.py)、[文件变更](../../../CoreService/src/modules/execution/api/file_mutations.py)、[进程服务](../../../CoreService/src/modules/execution/api/processes.py)及[RunReader 端口](../../../CoreService/src/modules/execution/ports.py)。

**边界。** 执行模块不决定产品方案，不将调用成功当作整体验收通过。模型调用门控通过只读运行接口检查当前状态，不需要持有完整运行服务。等待、审批后仍复核实时授权，模块接口和 ID 本身不授予权限。

**独立验证。** 检查拒绝、审批、撤销、路径逃逸、文件归属冲突、取消、未知效果恢复及完成操作不重复执行。

### 能力适配

**位置。** `CoreService/src/modules/capabilities/{models,browser,mcp,web,files,processes}/`；每个子模块使用自己的 `api/` 和 `internal/`。浏览器 JS、Schema 和原生宿主源码资源位于 `CoreService/src/builtin/browser_sdk/`，SDK 锁位于 `CoreService/src/data/sdk-runtime-locks/`，这些资源不构成新的业务模块。

**作用。** 封装外部协议、SDK、文件系统和进程执行后端。

| 子模块 | 职责 | 边界 |
| --- | --- | --- |
| `models` | 供应商参数、SDK 环境、模型/Embedding 调用与流式结果转换 | 接收凭据读取视图及授权回调，不拥有凭据管理或数据库接口 |
| `browser` | 固定快照内的浏览器场景、交互、截图和断言；配对 Electron Chromium 与显式原生 WebKit | 服务决定授权、资源与持久回执；桌面仅执行固定场景，新安全配置不冒充旧整树 AppContainer |
| `mcp` | 工具目录、会话、通知和 OAuth 协议适配 | OAuth 只取得原生 TokenStorage 扩展端口，不取得凭据后台 |
| `web` | 搜索、网页请求、内容转换及已授权发布后端 | 不把网页或服务商输出当作用户授权 |
| `files` | 受限读取、搜索、编辑准备、Git、包准备、配置文件和稳定捕获 | 使用已准入路径及内容访问端口；命令输出捕获和包准备依赖受控进程，不接入业务数据库 |
| `processes` | 命令、原生隔离、容器、通用 stdio、输出采集和进程终止 | 不反向依赖文件业务；不自动回退到更宽松环境，也不盲目重放未知效果 |

**输入与输出。** 输入是能力专用请求、授权回调和受限访问器；输出是实际结果、类型化事件、内容引用与后端诊断。

浏览器的公开执行端口为 `capabilities/browser/api/desktop_host.py` 和 `desktop_executor.py`。`CoreRuntime` 创建 `DesktopBrowserHost` 配对代理，`RuntimeAssembly` 将它注入 `ProcessService`。私有 HTTP／SSE 路由在 `service/internal/api/browser_hosts.py`；该跨进程边界不进入普通操作目录，也不是业务模块间的新 RPC 标准。代理只持有短期租约、固定资源和待确认报告，持久进度继续通过既有 Process 输出事务保存，不另建数据库。具体实现见[浏览器宿主](../../implementation/core-service/browser-sdk.md)。

**公开接口。** 各子模块的 `api/`。模型与 MCP HTTP 传输使用[CredentialReadView](../../../CoreService/src/modules/contracts/api/credentials.py)；文件捕获通过[SnapshotWriter / BlobReader](../../../CoreService/src/modules/contracts/api/snapshots.py)使用由调用方提供的内容存储；OAuth 使用[OAuthSession](../../../CoreService/src/modules/contracts/api/oauth.py)。

**边界。** 具体存储实现由调用方提供，能力代码不自行打开业务数据库。只读视图属于可信代码内部的接口收窄，不是新的操作系统沙箱；原生隔离、网络限制和动态授权继续生效。内置适配器是受信任代码，外部内容仍按不可信数据处理。

**独立验证。** 检查协议转换、真实结果、错误与控制信号、资源释放、SDK 进程资源路径和平台隔离。模拟传输覆盖协议；真实浏览器或操作系统能力仍需对应环境验收。

### 状态与存储

**位置。** `CoreService/src/modules/storage/`；记录和一致性读取业务位于 `internal/application/`，表、仓储、事务、数据库连接、Saver 和事件日志位于 `internal/persistence/`。内容寻址字节与快照内容也在此目录的 `blobs.py` 和 `file_snapshots.py`，本模块没有 `internal/integrations/`。各业务模块共享同一套事务与恢复机制。

**作用。** 一致地保存和提供持久事实及恢复依据。

**职责。** 管理连接、表、仓储、事务、版本前提、事件、检查点、快照引用、回执、记忆写入日志及引用保留。

检查点在 `checkpoint_saver.py` 保留业务写锁、任务租约与取消收束，`checkpoint_io.py` 负责原生 Saver 的一致读写，`checkpoint_codec.py` 和 `checkpoint_payloads.py` 实现库内无损共享块。跨模块只暴露原 Saver 接口及离线维护用的 `storage/api/checkpoint_compaction.py`；模型、能力和编排模块不读取块表。离线压实仍由服务维护入口持有独占锁，通过既有恢复日志替换已验证副本，具体表、依赖与恢复边界见[检查点存储](../../implementation/core-service/checkpoint-storage.md)。

**输入与输出。** 输入是有身份和版本前提的读取或状态变更；输出是版本化记录、内容引用、提交结果、冲突或恢复诊断。

**公开接口。** `storage/api/` 中的实体仓储与事实读取接口；新增明确的[运行上下文查询](../../../CoreService/src/modules/storage/api/run_context.py)、[冻结运行配置](../../../CoreService/src/modules/storage/api/run_configuration.py)、[恢复输入](../../../CoreService/src/modules/storage/api/replay_inputs.py)及[工作流活动查询](../../../CoreService/src/modules/storage/api/workflow_activity.py)。

验证报告的引用存在性通过 [ReportReceiptQueries](../../../CoreService/src/modules/storage/api/report_receipts.py) 查询，实现在 `storage/internal/application/report_receipts.py`。Agent 仅传入当前 Run 和已声明 ID 集合，取得同会话已存在 ID 的子集；不直接查询进程表，不取得其他记录或执行权。Agent 内的 `report_receipt_guard.py` 负责有界引用修正及原报告事实冻结，最终证据是否适用仍由原验证门禁决定。这里没有新增持久字段、服务间 RPC 或数据库版本。

会话历史 Run 通过 `service/internal/api/runs.py` → `agent/api/runs.py` 的 `RunService.list_session_runs` → [RunHistoryQueries](../../../CoreService/src/modules/storage/api/run_history.py) 同步调用。HTTP 保留固定快照分页，存储层以本会话可见消息关联的轮次查询，包含分支继承而排除分支以外的父会话记录；会话可见性与分页在同一事务核对。客户端不逐轮发起历史查询，也不直接访问数据库；不新增运行状态、事件或质量裁决。

Provider 作用域迁移通过 `execution/api/provider_scope_migration.py` 接收类型化请求；计划、依赖、授权与凭据复制策略属于 `execution`，文件 CAS 与替换属于 `capabilities.files`。新增的 [ConfigurationBatchStore](../../../CoreService/src/modules/storage/api/configuration_batches.py) 在原配置日志内预留和结算多文件写入，[ProviderScopeStore](../../../CoreService/src/modules/storage/api/provider_scope.py) 提供库存读取及凭据、会话、幂等结果的事务发布；对应 SQL 只在 `storage/internal/persistence/`。跨模块结果 DTO `MutationResult` 位于 `domain/mutations.py`，存量事务入口继续重导出同一个类型，没有扩大存储适配白名单。具体调用和恢复规则见[Provider 实现](../../implementation/core-service/provider-runtime.md#作用域迁移与恢复)。

**边界。** 业务规则不会因为一次数据库提交成功就被替代。稳定捕获、Git 和文件应用的实际文件系统操作归能力适配，存储继续拥有持久引用及事务。已有跨原生 Store 与业务表的写入日志继续保留，不宣称它们拥有一个不存在的共同事务。

[Connections](../../../CoreService/src/modules/storage/internal/persistence/connections.py) 持有数据目录实例锁，为业务 SQLAlchemy、LangGraph Saver 和 Store 分别管理连接；三者使用同一个 `zeek.db`，并不共享一个连接或一个通用事务。检查点、Store 业务和回执的跨边界一致性仍依靠既有身份、写入日志与恢复核对。文件字节位于内容寻址存储，数据库保存引用，数据库回滚不会自动回滚项目文件或外部服务。

**独立验证。** 检查真实数据库上的版本竞争、回滚、重复请求、写入日志恢复、检查点所有权和保留引用。

### 服务入口与装配

**位置。** [bootstrap.py](../../../CoreService/src/modules/service/bootstrap.py) 负责 HTTP 应用、路由、中间件和异常映射。[CoreRuntime](../../../CoreService/src/modules/service/internal/runtime/core_runtime.py) 管理进程内服务的生命周期。[RuntimeAssembly](../../../CoreService/src/modules/service/internal/runtime/assembly.py) 负责配置、协调、工作区、工作流、会话、受控操作及执行器的装配。[作业注册表](../../../CoreService/src/modules/service/internal/runtime/job_bindings.py) 集中定义 23 种后台作业的处理器、结果发布、超时与重试规则。

**作用。** 接收外部请求，创建模块资源并管理整个服务的生命周期。

**职责。** HTTP/SSE 传输校验、请求到业务接口的映射、模块依赖装配、后台运行与维护任务托管、关闭与释放。工作区、配置、导入导出等管理请求在此接入，具体准入和持久化交给对应模块。

**输入与输出。** 输入是客户端请求、配置与生命周期信号；输出是既有 API 响应、事件投影和受管理模块实例。

**公开接口。** 桌面和服务进程继续使用 [create_app](../../../CoreService/src/modules/service/api/app.py)。进程内工具可通过 [CoreRuntime](../../../CoreService/src/modules/service/api/runtime.py) 的 `async with runtime.serve() as services` 启动相同的恢复、调度和清理逻辑，无需导入 FastAPI。两种入口共享配置和服务实现，每次进入都会创建新一代服务对象。它们只在服务内部使用，客户端仍经过 HTTP 鉴权和资源归属检查。

**就绪与退出。** 数据库所有权、持久化恢复、审批路由和已启用的工作线程全部就绪后才开放业务请求。`/api/v1/health` 分别报告存储和整体可用性。启动、关闭或启动失败期间，`/readyz` 和业务接口返回可重试的 503。同一进程内禁止重复启动同一实例，也禁止用同一组连接重复打开数据库。退出时先停止接收请求，然后关闭维护任务、运行和进程、后台作业、授权与 MCP 连接，最后等待适配器加载结束并释放数据库。启动中途失败和连续取消都执行已经登记的清理动作。

**共享范围。** 一次启动共享模型容量、解析器、工作区资源服务和嵌入工厂。主会话与直接运行共用带 Agent 绑定的配置解析器，手动压缩和工作流草拟共用独立的解析器。每次模型调用仍使用当前授权回调和工作区范围，凭据、工具许可与实际会话不会因复用工厂而跨任务传递。作业审批和运行审批在原事务中路由，装配代码不接收事务对象。

**边界。** 服务入口不重新实现 Agent、记忆、权限或验收规则。其他模块不能反向导入服务装配；会话和 Workflow 不分别维护执行引擎。

**独立验证。** [进程内生命周期](../../../CoreService/tests/runtime/test_core_runtime.py)覆盖作业种类、禁用执行器、部分启动失败及重复取消。[HTTP 就绪测试](../../../CoreService/tests/api/test_runtime_lifecycle.py)在恢复过程中检查就绪状态，并验证重复启动不会破坏原服务。另需检查 HTTP 契约、本地访问限制、幂等请求、SSE 重连及错误映射。

### 公共契约

**位置。** `CoreService/src/modules/contracts/api/`。已存在的领域请求、结果、错误和持久化模型保留在 `CoreService/src/domain/`；不为模块拆分复制第二套 DTO。`builtin/` 与 `data/` 提供声明和资源，不是其他模块调用业务服务的后门。

**作用。** 承载跨模块必需的数据与端口，避免为使用一个类型而导入完整业务实现。

**职责。** 提供凭据和快照访问协议、原生 OAuth 存储扩展、可信权限事实、请求级观测值、来源标记和共享保护常量。错误继续复用 `ServiceError` / `Diagnostic`；已有公开及持久化模型继续使用 `domain` 的稳定定义。

**输入与输出。** 公共契约定义调用形状，不创建服务或派发任务。

**公开接口。** `contracts/api/`，例如[权限事实](../../../CoreService/src/modules/contracts/api/permissions.py)、[观测值](../../../CoreService/src/modules/contracts/api/observations.py)与[消息来源标记](../../../CoreService/src/modules/contracts/api/message_markers.py)。

**边界。** 不连接数据库或网络、不调用其他功能模块、不包含全局服务注册表。类型化身份仅用于校验，不能代替服务的可信准入。

**独立验证。** 检查接口可用范围、作用域参数传递、错误透传、序列化与 schema 兼容，以及领域模型不反向依赖执行实现。

## 固定通信标准

1. 同进程跨模块调用只使用 `api/` 或调用方定义的 `ports.py`；禁止导入其他模块的 `internal/`，能力子模块之间也遵守此规则。
2. 资源由服务装配或明确的宿主构建点提供，依赖按用途注入。禁止为方便调用传递完整驱动或服务集合；存量事务适配遵守下一节的例外清单。
3. 请求、结果、错误、来源和资源身份必须使用明确类型。沿用 LangChain/LangGraph 的公开消息、检查点和中断协议，不增加模块间 JSON/RPC。
4. I/O 继续使用异步接口，事件流保留类型与关联身份；纯规则计算保持同步，不把同步文件原语的迁移误当成新异步行为。
5. Run、Invocation、generation、逻辑操作键与配置摘要沿用原值。模块切换不能重新授权、重新创建副作用身份或跳过未知结果核对。
6. 审批、提问、取消和原生 interrupt 保留控制语义。重试由原责任层承担，新增模块不能叠加重试。
7. 需要结果时直接调用接口；进度和完成通知使用既有持久事件，SSE 只投影事实。事件不能成为重复执行或授权的替代入口。
8. 接口明确资源关闭方、取消方式和使用范围。新增能力必须同时提供 schema、有效例子、错误语义、权限事实及测试。

### 实际使用的调用与通信方式

| 场景 | 当前机制 | 代码位置与约束 |
| --- | --- | --- |
| 模块请求结果 | 同进程显式 Python 函数／对象方法；I/O 使用 `await` | `*/api/*.py` 暴露入口；不经过 HTTP、消息队列或 JSON 编解码来调用另一个业务模块 |
| 消费方只需要少量能力 | `Protocol`、只读视图或明确的回调参数注入 | `RunReader`、`RunContextReader`、`MemoryReadView`、`CredentialReadView`、`SnapshotWriter`；接口形状收窄不代替运行时授权 |
| 装配层连接双向行为 | 显式赋值受约束回调 | `RuntimeAssembly` 连接审批继续、运行成功后的记忆提取、MCP 配置变化等；不要求被调用模块反向导入服务层 |
| 后台推进任务 | 持久化状态／租约加 `asyncio.Event` 唤醒 | `RunDispatcher`、`JobDispatcher`、`AgentTaskScheduler`；唤醒只是调度提示，待办身份和状态仍从存储读取 |
| 父子 Agent 交流 | 持久化任务合同、任务事件和邮箱消息 | `AgentTaskRepository`、`AgentTaskMailbox`、`task_mailbox.py`；在模型安全边界按游标投递，不共享一个可随意修改的聊天列表 |
| 用户端观察执行 | 已提交事件经 EventLog 投影为 HTTP SSE | `service/internal/api/events.py`、`event_stream.py` 与 `storage/api/event_log.py`；游标关联订阅范围，重连不重新执行工具 |
| 调用 SDK／隔离进程／外部服务 | 能力模块自己的受控协议适配 | 模型 SDK worker、原生 stdio、浏览器宿主、MCP 和网络协议是进程／外部边界，不是业务模块间的新 RPC 标准 |

公开 `api/` 文件通常显式重导出同一实现对象，例如 `agent/api/zeek_agent.py` 指向 `agent/internal/runtime/zeek_agent.py`；部分公开门面会组合其他模块的公开接口。不能仅凭 `api/` 文件所在位置认定实现被复制或所有依赖已消除，实际导入仍须满足白名单。上述接口、回调和框架原生控制信号就是当前通信标准，没有统一的全局服务定位器或额外事件总线。

### 数据、错误与控制信号

| 信息 | 传递形式 | 必须保留的语义 |
| --- | --- | --- |
| 任务与配置 | `Run`、`RunConfiguration`、Agent 任务合同与框架状态 | 服务产生的 Run／Invocation／generation、配置摘要、任务修订和执行代次不能由角色描述替换 |
| 模型输入与输出 | LangChain 消息、严格报告模型和带来源的上下文值 | 用户原文、内部信息、工具数据和用户回答区分；摘要或成功文本不授予权限 |
| 业务失败 | `ServiceError`／`Diagnostic`、结构化工具错误 | 保留错误代码、阶段和恢复原因；仅服务入口把业务错误映射为 HTTP 响应 |
| 等待、审批和取消 | LangGraph 原生 interrupt／resume、停止信号及原执行控制 | 不能吞成普通成功、转成泛化失败或在下游重新创建副作用 |
| 持久事实 | 原仓储、事务和内容寻址引用 | 写入前提、ETag／期望版本、操作逻辑键、原始结果及引用归属保持一致 |

接口返回成功只说明该项调用成立。工具回执、子 Agent 报告和完整交付是三个不同层次；最终质量门禁继续核验输入、来源、进程结果和适用验收要求。报告分项引用的本地索引补齐不生成执行结果，也不能绕过这些核验。

## 典型调用链

### 接收任务、后台执行与客户端更新

```mermaid
sequenceDiagram
    participant Client as Desktop host / API client
    participant Service as service HTTP routes
    participant Agent as agent RunService
    participant Store as storage Database / EventLog
    participant Queue as service RunDispatcher
    participant Driver as agent RunDriver / LangGraph
    Client->>Service: POST session turn
    Service->>Agent: create_turn(input, idempotency_key)
    Agent->>Store: Commit turn, Run and frozen configuration
    Store-->>Agent: Accepted Run identity
    Agent-->>Service: Mutation result
    Service->>Queue: notify()
    Service-->>Client: Accepted result
    Queue->>Agent: claim(worker)
    Agent-->>Queue: Eligible Run
    Queue->>Driver: execute(run)
    Driver->>Driver: create_zeek_agent and run admitted stages
    Driver->>Store: Record state, messages, effects and checkpoints
    Client->>Service: GET events / GET run snapshot
    Service->>Store: Read committed facts within subscription scope
    Store-->>Service: Events or consistent snapshot
    Service-->>Client: SSE or snapshot response
```

会话首条消息由 `service/internal/application/session_starts.py` 原子接收 Session、首个 Run 和标题 Job；后续轮次经过 `service/internal/api/runs.py` 调用 `agent` 的运行服务。`RunDispatcher` 在同一服务进程内使用异步 worker；`notify()` 与持久化待办分开，重启先对账原运行、任务租约及检查点。[InterruptedExecutions](../../../CoreService/src/modules/storage/internal/application/interrupted_executions.py)统一处理启动恢复和执行器意外退出。只有持有原身份的执行才能结算。效果未知或存在待审批事项时，系统保留核对要求。

[EventScope 与 CommitSignals](../../../CoreService/src/modules/storage/internal/persistence/event_signals.py)让订阅者只在相关事件提交后重新查询日志。工作流订阅先按归属过滤，再分页。通知用于唤醒，持久日志与游标负责重放，权限检查仍在读取路径执行。

### 一次模型／工具调用

`agent/internal/runtime/agent_execution.py` 和 `agent_invocation.py` 装配本次图与中间件，`context` 通过公开接口组装历史、记忆视图、工具及容量信息。`execution` 的门控在实际调用前核对运行、模型、权限和取消状态，`capabilities.models` 再调用相应供应商适配。模型提出工具后，`agent` 的任务上下文适配器把类型化参数交给 `execution` 的操作／文件／进程服务；能力模块处理具体文件、进程或协议，结果经执行观测与 `storage` 保存后回到模型。

[InvocationTools](../../../CoreService/src/modules/agent/internal/runtime/invocation_tools.py)按本次调用允许的工具生成模型可见清单，并绑定执行处理器、锁和复核规则。内置参数结构可复用，各调用独立生成交给模型的描述。执行前 [AgentPolicy](../../../CoreService/src/modules/execution/internal/runtime/agent_policy.py)在一致视图中读取当前角色和任务归属，逐层核对运行限制与现行授权。工具模板不保存用户授权、工作目录或其他会话的运行对象。

```mermaid
flowchart LR
    A[agent graph and tool adapters] --> C[context input assembly]
    C --> M[memory read view]
    A --> E[execution admission and effect control]
    E --> P[capabilities models / files / processes / browser / MCP]
    E --> D[storage operations, messages and receipts]
    P --> R[Actual external or isolated result]
    R --> E
    D --> A
```

此图表示调用及结果流，箭头回到调用方不代表反向 Python 导入。执行层需要读取运行状态时，注入的是 `execution/ports.py` 的 `RunReader`，实际对象可以由 `agent` 提供；能力层需要凭据时取得的是 `CredentialReadView`，无需导入凭据管理服务。`context/api/summary_environment.py` 同样列出摘要需要的授权、模型工厂、运行读取及并发依赖，而不接收整个驱动对象。

### 动态子任务、记忆与恢复

主 Agent 的任务工具调用协调器完成合同准入，通过 `storage` 的任务仓储保存依赖、精确读写范围、归属和版本。`AgentTaskScheduler` 取得租约、调度已满足依赖的任务，`task_mailbox.py` 在模型边界按游标读取补充信息和任务事件。子任务结果按 `DeliveryReport`／`VerificationReport` 等严格协议返回，用户回答另存；父级接收或质量门禁核验后才改变正式交付状态。消息和任务 ID 不能扩大合同权限。

上下文读取长期事实时只调用 `memory/api/read.py` 的检索视图；用户显式修改记忆与后台自动提取经过记忆业务服务。`RuntimeAssembly` 将运行成功回调连接到 `MemoryExtractionService.accept_finished`，是否真正提取仍取决于冻结设置和来源条件，不能把回调连接写成“每轮都生成记忆”。提取使用原 Job 路径，持久事实和索引由 `storage` 及其原生 Store 保存。

恢复继续使用同一 Run／Invocation、任务合同、操作逻辑键和 LangGraph 检查点。缓存目录可以由持久字节重建，已完成的写入、命令和发布依原回执继续；未知结果先核对。服务层负责启动时对账和唤醒，不能通过调用一个模块的“重试”接口自动重做整条链路。

子任务启动恢复使用 [AgentTaskRecoveryRepository](../../../CoreService/src/modules/storage/api/agent_task_recovery.py) 读取中断和未知效果事实。Agent 负责选择 `unknown`、`cancelled` 或 `blocked`；存储在原事务内一起更新任务、撤销旧 worker 租约并追加事件。该链路不再向业务层回传原始连接或 SQL 回调；事件失败和版本冲突不能留下半次 fencing，也不释放历史文件归属或创建替代执行。

从交付检查点显式重放时，新的 Run 仍须重新验证，但不能因本次没有重新写文件而丢失原验证任务的读取范围。[verification_inputs](../../../CoreService/src/modules/storage/api/verification_inputs.py) 依据冻结预览核对会话、来源 Run 和检查点代次，仅恢复检查点中记录的验证 Invocation 的已准入读取合同。当前权限、文件快照和正式门禁照常复核；旧通过结论、其他 Run、未来代次、普通辅助任务和模型声称的依赖都不能扩展范围。此投影不创建文件写入或转移文件归属。

## 依赖与存量事务适配

下表列出九个顶层模块在 `module-boundaries.toml` 中允许的依赖方向。允许的边不代表每条都已使用。当前 `hyperagent` 在这些跨模块接口中只导入 `contracts`。`domain`、内置资源、第三方包和仅用于 `TYPE_CHECKING` 的类型引用不画作业务运行时边。

| 调用／导入方 | 允许依赖的顶层模块 |
| --- | --- |
| `service` | `hyperagent`、`agent`、`context`、`memory`、`execution`、`capabilities`、`storage`、`contracts` |
| `hyperagent` | `context`、`memory`、`storage`、`contracts` |
| `agent` | `context`、`memory`、`execution`、`capabilities`、`storage`、`contracts` |
| `context` | `memory`、`execution`、`capabilities`、`storage`、`contracts` |
| `memory` | `execution`、`capabilities`、`storage`、`contracts` |
| `execution` | `capabilities`、`storage`、`contracts` |
| `storage` | `capabilities`、`contracts` |
| `capabilities` | `contracts` |
| `contracts` | 无其他业务模块依赖 |

```mermaid
flowchart TD
    S[service 装配] --> A[agent 编排]
    S --> H[hyperagent 跨工作区协调]
    H --> K[contracts 公共契约]
    A --> C[context 上下文]
    C --> M[memory 长期记忆]
    A --> E[execution 受控执行]
    C --> E
    M --> E
    E --> D[storage 持久事实]
    A --> D
    C --> D
    M --> D
    E --> P[capabilities 适配器]
    D --> P
    P --> K
```

图展示主链，完整关系以上表和 TOML 为准。静态依赖方向不等于方法调用的全部方向：注入的端口和回调可以返回信息，而无需反向导入实现。存储可以使用文件捕获等底层能力；能力只能通过契约取得由宿主提供的受限内容访问器，不能反向依赖存储服务。类型检查阶段的接口引用不作为运行时调用环，但跨模块私有导入仍被拒绝。

能力子模块使用明确的单向公开接口依赖：`models → files / processes`，`browser → files / processes`，`mcp → processes / web`，`files → processes`，`processes → web`，`web` 不依赖其他能力。命令输出捕获和包准备位于 `files`；协议无关的 stdio 位于 `processes/api/native_stdio.py`，浏览器和 MCP 分别使用。`module-boundaries.toml` 的 `capabilities` 表单独声明这些依赖；边界检查同时核对顶层和能力子模块的运行时环。调用方仍使用公开接口，不能把模块边界当作运行时授权。

当前仍登记 198 个 SQL／原生 Store／事务适配文件，精确访问项列在 [storage-adapters.json](../../../CoreService/storage-adapters.json)。这些文件属于各模块内部的存量适配实现；表定义、连接和提交基础设施已经归到 `storage`，但不能据此宣称所有 SQL 已从业务文件抽离。

当前清单按模块分别为 `agent` 83、`execution` 66、`service` 36、`context` 10、`memory` 3 个文件。该数量是源码导入适配项，不是表数、数据库连接数或独立仓储数；应随清单和代码变化重新统计，不作为允许新增直接 SQL 的额度。部分文件仅保留构造阶段的 `Database` 类型；实际导入 SQLAlchemy 的业务文件为 172 个、直接表引用为 159 个，业务模块不再导入具体 `AsyncSqliteStore`。后续仍按完整业务链缩减，不以批量改名或隐藏 SQL 代替解耦。

保留这些访问是为了不把既有原子操作、锁顺序、Store 对账或回执前提拆散。后续修改这些适配时按完整业务操作提取仓储接口，并同步缩减清单；新增模块或新增直接存储导入会被边界检查拒绝。新增业务间通信仍使用窄类型接口，不能把清单当成任意传递数据库或扩大权限的依据。这是原方案“全部通过窄仓储访问”目标仍需逐链路完成的部分。

原始浏览器截图由存储模块读取。读取报告和返回图片清单时分别核对原 Run、会话和操作归属，执行模块保留原有查询入口。MCP 与工作流中断的结构和回答规则仍由各自模块解释；原生提问和启动恢复中的原子登记由已有的运行输入事务适配器负责。[截图读取](../../../CoreService/src/modules/storage/internal/application/browser_screenshots.py) · [问题登记](../../../CoreService/src/modules/execution/internal/application/run_inputs.py)

## 维护与验证入口

在 `CoreService/` 中执行：

```sh
python tools/module_boundaries.py
python tools/test_module.py context --list
python tools/test_module.py context -- -q
python tools/test_module.py memory -- -q
python tools/test_module.py capabilities.browser -- -q
python -m compileall -q src
ruff check src tests
```

模块及六个能力子模块的定向基线集合记录在 TOML 中，复用现有有意义的回归测试，不按源码重写一套测试。这些基线不是对应模块的全部用例；依赖、接口或恢复行为发生变化时，增加直接消费者和必要端到端覆盖。跨模块整批修改最后运行一次服务端全量，修复失败后只复验受影响集合。

边界检查不导入或启动应用，检查公开入口、私有导入、声明依赖、运行时循环、旧导入路径及存量存储访问扩张。它是代码维护约束，不能替代运行时权限或真实数据库、操作系统验证。SDK 工作进程、内置 Skill、浏览器资源、原生工具和许可随包资源路径仍须随构建核对。

模块拆分当时的测试结果、修复事项和验收范围见[首次拆分验证](../../archive/verification/core-service/modules-2026-10-29.md)；能力依赖及关键存储链路的后续改造见[解耦验证记录](../../archive/verification/core-service/module-decoupling-2026-10-31.md)。这些记录说明对应日期的覆盖及限制，不能当作后续版本自动通过。当前维护规则和可重复验证入口以上文及源码为准。

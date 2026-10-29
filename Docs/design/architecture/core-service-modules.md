---
status: current
reviewed: 2026-10-29
---

# CoreService 模块职责与通信标准

CoreService 在一个 Python 包、一个服务和现有构建体系内，按七个功能模块和一层公共契约组织。模块通过显式的公开接口协作，内部实现归所属模块维护。会话与 Workflow 仍共用 `create_zeek_agent`，没有增加模型阶段、网络通信层或独立发版机制。

模块定义和允许依赖由 [module-boundaries.toml](../../../CoreService/module-boundaries.toml)维护。代码位于 `CoreService/src/modules/`，已有持久化领域类型继续放在 `src/domain/`。原方案保留在[历史设计](../../archive/design/architecture/core-service-modules-plan-2026-10-29.md)。

## 总体结构

| 模块 | 作用 | 公开边界 | 主要内部实现 |
| --- | --- | --- | --- |
| `agent` | 推进任务、自主决策、动态协作和最终交付 | 完整 Agent 图、运行与任务控制 | 图节点、调度、任务工具装配、验证与交付 |
| `context` | 组装当前模型所需的信息 | 上下文组装、窗口说明、摘要与历史投影 | 输入选择、压缩、来源追踪、只读记忆注入 |
| `memory` | 管理跨会话长期事实 | 检索、显式修改、自动提取和索引业务 | 作用域、事实替代、去重、来源与失效规则 |
| `execution` | 核对调用权限并控制执行效果 | 权限策略、审批、操作、进程和调用观测 | 冻结配置、实时授权、资源归属、取消与恢复控制 |
| `capabilities` | 适配具体工具、供应商和操作系统 | 模型、浏览器、MCP、网页、文件及进程接口 | SDK 适配、受限文件访问、原生与容器后端 |
| `storage` | 保存和读取持久事实 | 仓储、事务、事件、检查点、快照与产物接口 | 数据表、数据库连接、写入日志和引用保留 |
| `service` | 接入外部请求并装配服务 | HTTP/SSE 与 `create_app` | 路由、生命周期、管理入口、后台任务托管 |
| `contracts` | 提供模块共同使用的值和端口 | 严格类型、受限访问协议和共享观测值 | 无业务服务实例、无数据库或外部连接 |

各模块使用 `api/` 声明可被其他模块导入的接口，`internal/` 保存实现。`ports.py` 描述调用方所需的窄接口；服务装配集中在 [service/bootstrap.py](../../../CoreService/src/modules/service/bootstrap.py)。部分模块内部仍按 `runtime`、`application`、`configuration` 等职责分组，这些名称不再是顶层跨模块入口。

公开接口使用显式导入和导出，保持已有对象、函数和框架类型的身份；没有通配符服务容器、动态代理导入或第二套业务实现。模型输入、图节点名称、检查点坐标、操作逻辑键、数据库格式和 HTTP/SSE 契约沿用原规则。

## 各模块的作用、职责和边界

### Agent 编排

**作用。** 负责完整任务推进，将主 Agent 的自主决策与可验证的最终交付连接起来。

**职责。** 管理会话与 Workflow 共用执行图、策略选择、动态子任务合同与依赖、并行调度、引导与取消、验证调度、修复或重新设计，以及最终交付授权。

**输入与输出。** 输入是已准入任务、冻结配置、运行身份和用户补充；输出是任务状态、协作请求、工具请求及带验收依据和限制的交付结果。

**公开接口。** [create_zeek_agent](../../../CoreService/src/modules/agent/api/zeek_agent.py)、[运行驱动](../../../CoreService/src/modules/agent/api/driver.py)、[运行管理](../../../CoreService/src/modules/agent/api/runs.py)。子任务调度由模块内部的 [AgentTaskScheduler](../../../CoreService/src/modules/agent/internal/runtime/agent_task_scheduler.py) 管理。包根的 `zeekagent.create_zeek_agent` 保持可用。

**边界。** 编排决定目标和策略；可信准入、实时授权与效果结算由执行和存储接口承担。编排中的工具适配代码负责连接任务上下文与执行器，不能因模型的角色说明、成功文字或重试请求直接扩大权限。具体 SDK 和操作系统实现由能力模块维护。

**独立验证。** 检查准入身份、任务协作、阶段路由、引导、交付门禁以及检查点继续。任务已经产生的文件、命令和外部效果仍使用原回执核对，不通过更换身份重做。

### 上下文管理

**作用。** 为每次模型请求提供相关、有来源且与当前任务一致的输入。

**职责。** 组装指导、历史、摘要、工具结果及长期记忆，管理窗口统计、压缩触发、摘要恢复和旧任务引用。实际模型输入和客户端窗口解释沿用同一套规则。

**输入与输出。** 输入是任务与模型信息、历史读取接口、记忆读取接口及摘要调用依赖；输出是消息、来源清单、压缩结果、窗口组成和诊断。

**公开接口。** [ContextAssembler](../../../CoreService/src/modules/context/api/context.py)、[窗口查询](../../../CoreService/src/modules/context/api/context_window.py)、[摘要执行](../../../CoreService/src/modules/context/api/summary_runner.py)和[SummaryEnvironment](../../../CoreService/src/modules/context/api/summary_environment.py)。

**边界。** 上下文收到 `MemoryReadView`，不能通过该对象修改记忆或取得数据库。记忆注入的运行信息由 `RunContextReader` 提供；摘要执行接收明确列出的依赖，不再接收整个 `RunDriver`。召回事实不能变成授权，压缩摘要不能替代操作回执。部分旧上下文持久化适配仍在下文登记范围内。

**独立验证。** 检查压缩前后需求及来源保留、最新作用域读取、窗口一致性、旧任务恢复，以及摘要调用期间的权限、取消和有限重试。

### 长期记忆

**作用。** 管理跨会话事实与生命周期，供任务按作用域检索。

**职责。** 处理显式记住、版本化修改、事实替代、删除抑制、关键词与语义检索、冻结来源的提取、去重及索引重建的业务判断。

**输入与输出。** 输入是可信作用域、查询、写入依据、期望版本或冻结提取来源；输出是事实、来源与版本、变更结果、检索诊断及提取进度。

**公开接口。** [MemoryService](../../../CoreService/src/modules/memory/api/memories.py)、[MemoryReader / MemoryReadView](../../../CoreService/src/modules/memory/api/read.py)、[自动提取](../../../CoreService/src/modules/memory/api/memory_extraction.py)和[语义检索](../../../CoreService/src/modules/memory/api/semantic_memory.py)。读取视图只转发检索，不缓存成过期事实，也不暴露创建、修改或存储管理方法。

**边界。** 把事实注入本轮输入属于上下文；工具写入仍经过执行准入；权威 Store、写入意图和删除抑制的数据结构由存储维护。现有提取与语义索引中的持久化适配保持原事务和日志顺序，列入存量适配清单。默认检索开启、自动提取关闭，未配置 Embedding 时使用关键词检索。

**独立验证。** 检查作用域隔离、替代与版本冲突、删除后不复活、提取来源、检索开关，以及跨 Store 中断后继续结算原变更。

### 受控执行

**作用。** 把请求转换为具有实时权限、明确归属和可核对效果的执行。

**职责。** 维护权限判断、配置与能力准入、审批及提问、精确文件归属核对、模型与工具观测、取消、单次调用超时、原有限重试和未知效果对账。

**输入与输出。** 输入是类型化请求、服务产生的运行身份、已核对的资源及权限事实；输出是结果、证据引用、操作回执、明确错误或原生控制信号。

**公开接口。** [权限策略](../../../CoreService/src/modules/execution/api/permissions.py)、[操作服务](../../../CoreService/src/modules/execution/api/operations.py)、[文件变更](../../../CoreService/src/modules/execution/api/file_mutations.py)、[进程服务](../../../CoreService/src/modules/execution/api/processes.py)及[RunReader 端口](../../../CoreService/src/modules/execution/ports.py)。

**边界。** 执行模块不决定产品方案，不将调用成功当作整体验收通过。模型调用门控通过只读运行接口检查当前状态，不需要持有完整运行服务。等待、审批后仍复核实时授权，模块接口和 ID 本身不授予权限。

**独立验证。** 检查拒绝、审批、撤销、路径逃逸、文件归属冲突、取消、未知效果恢复及完成操作不重复执行。

### 能力适配

**作用。** 封装外部协议、SDK、文件系统和进程执行后端。

| 子模块 | 职责 | 边界 |
| --- | --- | --- |
| `models` | 供应商参数、SDK 环境、模型/Embedding 调用与流式结果转换 | 接收凭据读取视图及授权回调，不拥有凭据管理或数据库接口 |
| `browser` | 固定快照内的浏览器场景、交互、截图和断言 | 保留现有隔离、网络准入、证据与环境失败语义 |
| `mcp` | 工具目录、会话、通知和 OAuth 协议适配 | OAuth 只取得原生 TokenStorage 扩展端口，不取得凭据后台 |
| `web` | 搜索、网页请求、内容转换及已授权发布后端 | 不把网页或服务商输出当作用户授权 |
| `files` | 受限读取、搜索、编辑准备、Git、配置文件、稳定捕获 | 使用已准入路径及内容访问端口；不接入业务数据库 |
| `processes` | 命令、原生隔离、容器、输出采集和进程终止 | 不自动回退到更宽松环境，也不盲目重放未知效果 |

**输入与输出。** 输入是能力专用请求、授权回调和受限访问器；输出是实际结果、类型化事件、内容引用与后端诊断。

**公开接口。** 各子模块的 `api/`。模型与 MCP HTTP 传输使用[CredentialReadView](../../../CoreService/src/modules/contracts/api/credentials.py)；文件捕获通过[SnapshotWriter / BlobReader](../../../CoreService/src/modules/contracts/api/snapshots.py)使用由调用方提供的内容存储；OAuth 使用[OAuthSession](../../../CoreService/src/modules/contracts/api/oauth.py)。

**边界。** 具体存储实现由调用方提供，能力代码不自行打开业务数据库。只读视图属于可信代码内部的接口收窄，不是新的操作系统沙箱；原生隔离、网络限制和动态授权继续生效。内置适配器是受信任代码，外部内容仍按不可信数据处理。

**独立验证。** 检查协议转换、真实结果、错误与控制信号、资源释放、SDK 进程资源路径和平台隔离。模拟传输覆盖协议；真实浏览器或操作系统能力仍需对应环境验收。

### 状态与存储

**作用。** 一致地保存和提供持久事实及恢复依据。

**职责。** 管理连接、表、仓储、事务、版本前提、事件、检查点、快照引用、回执、记忆写入日志及引用保留。

**输入与输出。** 输入是有身份和版本前提的读取或状态变更；输出是版本化记录、内容引用、提交结果、冲突或恢复诊断。

**公开接口。** `storage/api/` 中的实体仓储与事实读取接口；新增明确的[运行上下文查询](../../../CoreService/src/modules/storage/api/run_context.py)、[冻结运行配置](../../../CoreService/src/modules/storage/api/run_configuration.py)、[恢复输入](../../../CoreService/src/modules/storage/api/replay_inputs.py)及[工作流活动查询](../../../CoreService/src/modules/storage/api/workflow_activity.py)。

**边界。** 业务规则不会因为一次数据库提交成功就被替代。稳定捕获、Git 和文件应用的实际文件系统操作归能力适配，存储继续拥有持久引用及事务。已有跨原生 Store 与业务表的写入日志继续保留，不宣称它们拥有一个不存在的共同事务。

**独立验证。** 检查真实数据库上的版本竞争、回滚、重复请求、写入日志恢复、检查点所有权和保留引用。

### 服务入口与装配

**作用。** 接收外部请求，创建模块资源并管理整个服务的生命周期。

**职责。** HTTP/SSE 传输校验、请求到业务接口的映射、模块依赖装配、后台运行与维护任务托管、关闭与释放。工作区、配置、导入导出等管理请求在此接入，具体准入和持久化交给对应模块。

**输入与输出。** 输入是客户端请求、配置与生命周期信号；输出是既有 API 响应、事件投影和受管理模块实例。

**公开接口。** [create_app](../../../CoreService/src/modules/service/api/app.py)；依赖创建集中在 [bootstrap](../../../CoreService/src/modules/service/bootstrap.py)。CLI、包入口和桌面内置服务使用新入口，前端 HTTP/SSE 契约不变。

**边界。** 服务入口不重新实现 Agent、记忆、权限或验收规则。其他模块不能反向导入服务装配；会话和 Workflow 不分别维护执行引擎。

**独立验证。** 检查 HTTP 契约、本地访问限制、幂等请求、启动/释放生命周期、SSE 重连及错误映射。

### 公共契约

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

## 依赖与存量事务适配

```mermaid
flowchart TD
    S[service 装配] --> A[agent 编排]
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
    P --> K[contracts 公共契约]
```

图展示主要调用关系，完整允许依赖以 TOML 为准。存储可以使用文件捕获等底层能力；能力只能通过契约取得由宿主提供的受限内容访问器，不能反向依赖存储服务。类型检查阶段的接口引用不作为运行时调用环，但跨模块私有导入仍被拒绝。

本轮迁移保留了 210 个已存在的 SQL/原生 Store/事务适配文件，精确访问项列在 [storage-adapters.json](../../../CoreService/storage-adapters.json)。这些文件属于各模块内部的存量适配实现；表定义、连接和提交基础设施已经归到 `storage`，但不能据此宣称所有 SQL 已从业务文件抽离。

保留这些访问是为了不把既有原子操作、锁顺序、Store 对账或回执前提拆散。后续修改这些适配时按完整业务操作提取仓储接口，并同步缩减清单；新增模块或新增直接存储导入会被边界检查拒绝。新增业务间通信仍使用窄类型接口，不能把清单当成任意传递数据库或扩大权限的依据。这是原方案“全部通过窄仓储访问”目标仍需逐链路完成的部分。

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

迁移阶段的测试结果、修复事项和待确认的应用验收见[2026-10-29 验证记录](../../archive/verification/core-service/modules-2026-10-29.md)。

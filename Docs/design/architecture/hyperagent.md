---
status: planned
reviewed: 2026-11-17
---

# HyperAgent 设计与实施方案

本文定义 ZeekAgent 原生 HyperAgent 的能力边界、工程方案与验收标准。**HyperAgent 是覆盖所有本地工作区 Agent 的全局协调与指挥层，不直接参与具体任务执行。** 它负责目标分派、优先级与依赖协调、进度跟踪、指令传递、停止恢复及结果汇总；任务分析、实现、测试、浏览器验收和产物交付全部由工作区 Agent 承担。

**实施顺序确定为本地闭环优先，采用 ZeekAgent 原生实现。** GitHub、飞书及其他通讯软件接入、远程派单与外部发布统一放在第 17 节未来路线，不作为首版的依赖、工程任务或发布条件。

HyperAgent 尚未实现。本文中的新增类型、接口、调度行为及性能门槛都是待实现设计；本次仅更新文档，不实施源码、数据库或客户端变更。“本地闭环”指任务管理与状态保存在本地服务中，模型调用和任务工具仍遵循用户已有的服务商与网络权限配置。

## 1. 定位与确定的实现路线

**一个本地 CoreService 对当前用户提供一个全局 HyperAgent，统一协调所有工作区中的 Agent。** 工作区筛选仅改变视图，不创建不同的 HyperAgent。用户提交总体目标后，HyperAgent 确定由哪些工作区 Agent 承接、各自交付什么、如何衔接、何时等待或继续，并根据服务校验后的汇报展示总体状态。

**HyperAgent 不属于任何工作区，没有项目执行身份或项目工作环境，不能直接承担任何实际项目工作。** 它的身份没有所属 `workspace_id`，也没有项目工作目录、文件合同、工具执行租约或项目执行 Run。指令携带的目标工作区属于被指挥的 Agent，不能成为 HyperAgent 自身的执行上下文。当前 UI 选中的工作区也不得注入它的身份。

例如，用户要求工作区 A 的服务和工作区 B 的页面完成一次配套改动。HyperAgent 将服务侧目标交给 A 的 Agent，将页面侧目标交给 B 的 Agent，记录接口交付依赖；A 汇报经过验收的接口资料后，HyperAgent 将授权共享的结果引用交给 B。具体代码、测试、界面操作和集成验收由对应工作区 Agent 完成，HyperAgent 只汇总进度、阻塞与结果。单工作区任务沿用同一分工。

| 已确定的决定 | 工程含义 |
|---|---|
| 原生实现 | 在 Python CoreService、现有存储和 Electron／React 客户端内增加能力 |
| 全局协调、工作区执行 | HyperAgent 指挥所有工作区 Agent；每个工作区 Agent 使用现有 `create_zeek_agent` 执行内核 |
| 协调者没有所属工作区 | HyperAgent 身份为系统级协调者，项目执行身份只能属于承接指令的工作区 Agent |
| 协调者不具备任务执行工具 | HyperAgent 只能查看概要、派工、传递指令与执行控制，不能读写项目代码、运行命令或操作浏览器 |
| 全局目标与局部工单分离 | 一个总体目标可以关联多个工作区工单；每个执行工单仍只绑定一个工作区的会话和资源 |
| 用户明确创建或纳入任务 | 首版不扫描全部文件、会话或系统活动来推断新目标 |
| 本地事件驱动 | 用户输入、问题处理和真实运行状态变化驱动协调，空闲时不调用模型轮询 |
| 普通／Goal 独立保留 | HyperAgent 管理任务生命周期，普通／Goal 决定单次执行的验收策略 |
| 外部连接留到未来 | 首版不建设外部来源账号、远程身份、Webhook、消息回投或远端发布队列 |

原生路线在现有 CoreService 中建设全局协调器及受限的协调模型调用，复用 ZeekAgent 的模型路由、领域接口和客户端。它不引入 DSH／Cordis、独立 DSH 服务或第二套任务执行图。HyperAgent 不能作为普通工作区执行 Agent 启动并继承其完整工具集。

“协调所有工作区”与“所有执行资源可以互相访问”是两件事。全局指挥范围覆盖当前用户的全部工作区，实际指令仍按工作区权限、目标范围和现有任务合同准入。未获授权的工作区显示待授权或不可执行，不能被模型隐式接管。

| 核读对象 | 固定版本 | 用途 |
|---|---|---|
| DeepSeek 原型 | `8c32a9dc5d72c033816c6a8110b37f40cf94fba4`，提交时间为 2026-10-31 UTC | 分析公开原型实际实现 |
| ZeekAgent 源码基线 | `de9654d1f942280e343284615c9731414d5995ad` | 确定已有能力和工程接入点 |
| ZeekAgent 数据库 | `current-11` | 设计新增结构的显式升级路径 |

后续文档提交未改变上述源码基线。实施前应重新核对当时实际版本。上游 README 将项目定位为研究原型，并说明公开版本与内部实现、设计文章存在差异。[上游 README][D1]

## 2. DeepSeek 原型的作用与可借鉴机制

### 2.1 原型如何工作

原型面向一个 GitHub 仓库，通过 GitHub 和可选飞书来源获取事件。主 Session 判断如何处理，执行 Session 在自己的目录中工作，结果回到原讨论。管理面板展示等待人工处理的任务与系统问题，模型、工具和 Session 能力由 DeepSeek Harness 提供。[项目说明][D1] [宿主依赖][D2] [管理面板][D16]

```mermaid
flowchart LR
  Source[外部来源] --> Trigger[持久事件]
  Trigger --> Gate[身份与策略准入]
  Gate --> Eval[主 Session 研判]
  Eval --> Ticket[带授权范围的工单]
  Ticket --> Assignment[派工与执行 Session]
  Assignment --> Report[报告或人工问题]
  Report --> Outbox[持久投递队列]
  Outbox --> Channel[原讨论]
  Trigger --> Subscription[讨论订阅]
  Subscription --> Assignment
```

### 2.2 本地 HyperAgent 借鉴什么

| 原型机制 | 具体作用 | 首版本地对应设计 |
|---|---|---|
| 持久事件 | 保存输入、处理位置与处理结果 | 保存本地用户请求与运行事件引用，重启后核对未处理记录 |
| 准入与研判 | 规则约束模型可执行的决策 | 本地用户授权、工作区身份和现有任务权限共同约束派工 |
| Ticket 与 Mandate | 将任务和批准范围长期关联 | 总体目标下的各工作区工单分别绑定执行身份和授权 |
| 后续消息归属 | 同一问题回到原执行者 | 明确指定工单的输入进入对应 Run 或同一 Development 的后续 Turn |
| 协调与执行分工 | 协调层管理派工，执行者完成实际工作 | 全局 HyperAgent 只指挥，所有工作区 Agent 承担具体实现与验收 |
| 持久副作用 | 状态事务提交后再执行耗时动作 | 在短事务中登记派工／输入意图，现有 JobDispatcher 执行 |
| 人工介入与恢复 | 等待问题处理后继续工作 | 引用原审批、用户问题、Operation 和检查点 |

这些概念来自原型的领域模型与 `Engine`。`Engine` 提供按角色划分的窄事务接口，运行时在事务外执行网络和 Session 操作。[领域模型][D3] [Engine][D4] [运行时架构][D14]

### 2.3 持续运行的依据与适配边界

原型使用 SQLite 保存事件、工单、派工和待执行效果，后台循环负责唤醒和退避。回复回执与投递任务一起保存，GitHub 评论通过稳定标记查询已发送结果。忙碌时中断的执行可以建立新的 Assignment，并提供恢复说明。[存储][D5] [效果队列][D6] [Outbox][D7] [GitHub 回复][D8] [执行者实现][D15]

原型中执行目录和命令包装不构成安全边界；自动合并条件主要由提示词约束；Executor 的 ready 报告也不能直接等同于 ZeekAgent 的正式验收通过。HyperAgent 应把这些判断放在现有服务权限、操作回执和质量门禁中。上游外部合并与消息回投机制仅作为未来接入研究材料。[执行说明][D9] [Assignment 与报告][D10] [授权模型][D11]

提示词与 Skill 用于角色说明、沟通和知识组织。HyperAgent 的持续能力依赖持久状态、确定性转移、执行身份与证据，不能用增加一段系统提示词或持续创建子 Agent 来代替这些工程机制。[提示词机制][D12]

原型采用 MIT 许可。后续如果复用实质性代码或文本，应保留对应版权与许可；首版实现不依赖其运行时或插件。[上游许可][D13]

## 3. 与现有 ZeekAgent 能力的分工

### 3.1 已有能力与实际接入点

| 当前能力 | 实际入口 | HyperAgent 的用法 |
|---|---|---|
| 完整 Agent 图 | [zeek_agent.py](../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py) | 供工作区 Agent 完成实现、内部协作、验收和交付；HyperAgent 不运行这套执行图 |
| 首轮创建与幂等性 | [session_starts.py](../../../CoreService/src/modules/service/internal/application/session_starts.py) | 为新工单创建正常会话和首轮 Run |
| Run 准入 | [RunService 与 RunAdmission](../../../CoreService/src/modules/agent/internal/application/runs.py) | 在派工事务内校验工单版本、工作区和授权 |
| 持久运行调度 | [RunDispatcher](../../../CoreService/src/modules/service/internal/runtime/dispatcher.py) | 复用执行槽、取消与重启恢复 |
| 后台 Job | [JobService](../../../CoreService/src/modules/storage/internal/application/jobs.py)、[JobDispatcher](../../../CoreService/src/modules/service/internal/runtime/job_dispatcher.py) | 同事务记录协调意图和后台处理任务 |
| 运行中输入 | [RunInputService](../../../CoreService/src/modules/execution/internal/application/run_inputs.py) | 在原安全边界消费用户补充要求 |
| 检查点继续 | [RunContinuationService](../../../CoreService/src/modules/agent/internal/application/run_continuations.py) | 核对 Run、generation、检查点和未知 Operation |
| 子任务协作 | [TaskExecutor](../../../CoreService/src/modules/agent/internal/runtime/task_executor.py) | 由当前 Agent 按任务需要委派和集成成果 |
| 目标与历史归属 | [development_routing.py](../../../CoreService/src/modules/agent/internal/application/development_routing.py) | 后续 Turn 使用正确目标与历史上下文 |
| 验收与交付 | [VerificationStage](../../../CoreService/src/modules/agent/internal/runtime/verification_stage.py)、[DeliveryStage](../../../CoreService/src/modules/agent/internal/runtime/delivery_stage.py) | 用真实验收、快照和交付记录判断完成 |
| 工作区隔离 | [工作区与工具](../../implementation/core-service/workspace-and-tools.md) | 沿用路径范围、候选空间与受控集成 |
| 桌面网络与视图 | [Electron 宿主](../../implementation/studio-client/electron-host.md)、[传输容量](../../../StudioClient/desktop/transport/capacity.ts) | 通过现有桥和 SSE 显示状态、调用控制接口 |

首版需要补齐的是全局目标、全部工作区 Agent 的状态视图、受限协调工具、工作区间交付依赖、各工单的执行绑定、转移记录与结果汇总。已有执行服务承担的文件写入、工具重试、审批和检查点能力继续由其原模块负责。

### 3.2 HyperAgent、主 Agent、子 Agent 与 Goal

| 层次 | 负责决定 | 不应重复承担的职责 |
|---|---|---|
| HyperAgent | 选择承接工作区 Agent、分配目标、协调优先级与交付依赖、发送指令、跟踪和汇总 | 不分析项目实现细节，不写代码、执行命令、测试、操作浏览器或亲自验收 |
| 工作区 Agent，即当前 Run 的主 Agent | 在所属工作区理解任务、制定技术计划、选择工具、委派、集成、修复、验收和交付 | 不因收到 HyperAgent 指令而绕过权限或读取其他工作区私有资源 |
| 子 Agent | 完成有明确合同、范围与交付物的子任务 | 不拥有其他工单或绕过父任务的文件归属 |
| 普通／Goal | 当前任务的验收投入、证据要求及收敛规则 | 不负责长期工单生命周期或扩大授权 |

当前 `TurnCreate.verification_strategy`、`VerificationPolicy` 和客户端 `GoalControl` 已支持普通／Goal。本方案按实际源码保留这些策略。[Run 输入](../../../CoreService/src/domain/runs.py) [策略类型](../../../CoreService/src/domain/verification_policy.py) [验证策略实现](../../implementation/core-service/goal-verification.md)

HyperAgent 创建任务时继承有效验证策略，后续调整必须由用户或已授权的配置动作产生可追踪修订。它不增加独立的“总验收 Agent”，也不通过压低 Token 上限或省略必要检查获得效率。性能改善应来自去重、正确恢复和复用有效证据。

“工作区 Agent”在本文中是具有明确工作区、Session、Development 和 Run 身份的现有任务执行 Agent，不表示每个文件夹常驻一个模型进程。一个工作区可以有多个任务 Agent，全局视图逐项展示它们的状态与承接关系。HyperAgent 的工作分解停留在责任、目标、交付物和依赖层面，技术实现步骤由工作区 Agent 自主制定。

### 3.3 用运行时能力保证职责边界

| HyperAgent 可调用的协调能力 | 由宿主校验的范围 |
|---|---|
| 查看所有工作区及 Agent 状态概要 | 当前用户的工作区、真实运行身份与授权范围 |
| 分配目标、指定交付物、关联依赖 | 承接工作区、用户目标修订、无循环依赖与有效授权 |
| 发送指令、调整优先级 | 确切工单与 Agent 身份、指令版本和共享调度容量 |
| 暂停后续派工、停止或请求恢复 | 原控制接口、停止意图、generation 与检查点 |
| 读取结构化汇报与结果引用 | 已授权的汇报摘要、证据状态和产物引用 |
| 汇总进度、请求用户决策 | 与真实工单状态一致，不自行代替用户批准权限 |

文件读取／编辑、Shell、测试运行、浏览器操作、图像验收、产物修改和代码审查工具不注册到 HyperAgent 的模型工具集中。宿主还应在调用入口检查协调身份，拒绝通过通用工具调用、任意脚本、完整执行图或伪造工作区 Run 绕过这项限制。需要调查或复查时，HyperAgent 向相应工作区 Agent 下达明确目标，由后者取得证据并汇报。

协调身份在服务端固定为 `coordinator`，没有可变的所属工作区字段。派工命令由服务为接收者建立或查找独立的工作区执行身份；HyperAgent 不能通过自行填写 `workspace_id`、`run_id` 或角色字段切换为执行者。即使用户要求“由 HyperAgent 直接修复”，也应将实际工作委派给工作区 Agent。不存在为了应急而临时给 HyperAgent 加载项目工具的降级路径。

协调调用以 `coordinator_id`、`objective_id` 和协调 Job 身份审计；派工后另行记录接收工单及工作区 Run。缺少所属工作区只表示协调身份，绝不能被底层通用工具解释成不受工作区限制的执行权限。

## 4. 首版本地能力边界

### 4.1 必须形成的闭环

| 能力 | 首版行为 | 边界 |
|---|---|---|
| 全局总览 | 查看当前用户所有本地工作区及其 Agent、任务、负载和阻塞 | 切换当前工作区不会改变 HyperAgent 的指挥范围 |
| 接收和分配目标 | 将用户总体目标分配给一个或多个工作区 Agent，指定交付物、依赖与验证策略 | 目标工作区须明确，授权范围由服务核对 |
| 绑定执行 | 为工作区工单创建或明确纳入正常 Session，绑定 Development 与 Run | 一个执行工单同时最多一个活动 Assignment |
| 指挥工作区 Agent | 发送目标、补充指令、优先级与控制命令，接收结构化汇报 | 具体调查、编码、测试和验收由工作区 Agent 执行 |
| 协调跨工作区依赖 | 将上游已交付的授权结果引用传递给下游工作区 Agent | 不直接复制或修改文件，不开放工作区之间的任意访问 |
| 衔接后续输入 | 用户明确选择任务补充需求，服务将输入投递到正确执行 | 首版不根据主题相似度自动跨会话归并任务 |
| 等待人工处理 | 展示原审批或问题，处理后按原协议继续 | 不把问题答复复制成新的独立任务 |
| 暂停跟进 | 阻止新的自动派工与后续 Turn，保存待处理输入 | 已经活动的 Run 继续执行；需要中止时使用“停止任务” |
| 停止任务 | 持久记录停止意图，撤销排队动作，沿原取消路径安全结算 | 未完成安全停止前显示“正在停止”，不能假报已停止 |
| 重启核对 | 从持久身份核对已有 Run、Job、输入和操作结果 | 未知效果不重做；用户停止过的任务不自动启动 |
| 汇总完成情况 | 汇总服务验证过的工作区 Agent 汇报与验收状态 | 不亲自执行验收；局部任务结束不等于总体目标完成 |
| 纳入已有任务 | 用户明确选择同工作区的 Session 与 Development | 冲突或多个目标不明确时不静默接管；首轮可先只支持新建 |

### 4.2 任务拆分与自动继续的范围

HyperAgent 可以把一个总体目标拆成分属不同工作区的责任与交付物，记录谁依赖谁、何种成果满足交接条件。这是全局工作分配，不是具体编码计划。每个工作区 Agent 继续使用原任务计划和子任务合同完成内部技术拆分，HyperAgent 不重复维护该工作区内部的实现步骤。

跨 Run 的协调基于明确事实：用户提交新输入、前置工作区交付完成、原问题已解决、原审批已完成，或原恢复协议确认可继续。当前 Run 内的实现、修复与验收循环由工作区 Agent 负责。运行失败或验收受阻时，HyperAgent 可以依据真实汇报重新安排责任或请求决策；没有新事实时不能不断新建 Run 期待结果变好。

连续自动动作必须有原始授权、当前因果事件和有效转移记录。同一输入／证据／环境修订下，相同继续意图只能生效一次。活动 Run 仍存在时，HyperAgent 不能在其旁边建立第二个主执行来“加速恢复”。

### 4.3 首版之外的能力

GitHub、通讯软件、远程派单、Webhook、远端发布和多平台身份均进入未来路线。定时任务、后台全盘扫描、自动推断新需求、无人值守常驻与自我修改规则也不纳入本次本地闭环。所有本地工作区 Agent 的统一指挥和明确交付依赖属于首版范围；跨工作区任意读写不属于协调权限。

正常任务可以继续使用已经授权的工具，包括必要的网络访问。这里推迟的是 HyperAgent 新增的外部任务来源与交付渠道，不影响现有工具本身的权限定义。

## 5. 原生架构与调用边界

```mermaid
flowchart TB
  UI[全局 HyperAgent 入口] --> Bridge[受信 Electron 桥]
  Bridge --> API[总体目标 / 全部工作区 / 控制 API]
  API --> Hyper[HyperAgent 仅协调与指挥]
  Hyper --> Guard[协调工具白名单 / 授权与版本准入]
  Guard --> State[目标 / 工作区工单 / 依赖 / 转移事务]
  State --> Dispatch[原 JobDispatcher 与 RunDispatcher]
  Dispatch --> AgentA[工作区 A 的 Agent]
  Dispatch --> AgentB[工作区 B 的 Agent]
  AgentA --> ExecuteA[原执行内核 / 子任务 / 工具 / 验收]
  AgentB --> ExecuteB[原执行内核 / 子任务 / 工具 / 验收]
  ExecuteA --> Facts[服务校验后的进度 / 阻塞 / 交付汇报]
  ExecuteB --> Facts
  Facts --> Hyper
  State --> Events[原事件日志与 SSE]
  Events --> Bridge
  Bridge --> Views[全局指挥页与原工作区会话视图]
```

### 5.1 模块职责

| 模块 | 新增职责 | 调用方式 |
|---|---|---|
| `service` | 全局 API、全部工作区 Agent 发现、事件订阅与装配 | 通过各模块 `api/` 或调用方窄端口 |
| `agent` | 总体目标、工作分配、指令、依赖与结果汇总 | 协调模型只得到协调工具，工作区 Agent 使用原执行服务 |
| `execution` | 协调身份的工具边界、工单授权、实时撤权与恢复准入 | 协调命令与工作区真实效果分别检查 |
| `storage` | 新增工单结构、短事务、唯一键、事件处理位置与查询 | 复用原业务数据库与 Job 机制 |
| 客户端 | 任务列表、原因与动作、跳转到原会话和结果视图 | React 通过既有受信桌面桥访问服务 |

现有模块依赖方向保持有效。首版无需新增平台适配器，也无需修改 `capabilities/web` 来实现本地接单。[模块边界](../../../CoreService/module-boundaries.toml)

### 5.2 协调器如何做决定

协调器读取总体目标、所有相关工作区 Agent 的概要、工单、交付依赖与真实运行状态。停止、去重、状态汇总、依赖是否满足和恢复准入使用确定性规则；目标应由谁承接、工作区之间如何分工、发生阻塞后如何重新安排，可以由受限的协调模型给出指挥方案。

协调模型复用已有模型路由与请求容量，以有限 Job 处理有实质变化的目标或汇报。输出包含承接工作区、目标、交付物、依赖、优先级和理由，不包含由 HyperAgent 执行的项目代码、测试或浏览器动作。服务校验方案后，才建立对应工单并给工作区 Agent 下达指令。项目细节不足时，安排工作区 Agent 调查并汇报。

每次协调转移只在短事务内固定意图并排入 Job。协调模型调用在事务外进行，工作区内的文件、浏览器和工具操作由其 Agent 执行。提交指挥方案时重新核对总体目标修订、相关工单版本、授权及依赖，迟到方案不得覆盖新要求。

### 5.3 事件订阅与补偿

订阅所有工作区已有 Agent 的运行事件，把运行终态、问题处理和成果变更映射到对应工单与总体目标。尚未纳入目标的 Agent 也在全局视图显示，改变其任务范围需要正常的绑定与授权检查。订阅位置按工作区保存，一个工作区故障不阻塞其他工作区；SSE 只用于通知客户端。

事件游标过期或服务重启时，根据活动工单索引逐项读取权威 Run、Job、问题与 Operation 状态，重建投影。补偿过程不重新执行用户命令，不全量扫描所有会话正文，也不为历史事件逐条调用模型。

## 6. 最小数据模型与执行身份

### 6.1 首版新增持久对象

| 对象 | 核心字段 | 必须成立的关系 |
|---|---|---|
| `HyperObjective` | `id`, `client_request_id`, `goal_ref`, `input_revision`, `intent`, `version`, `closure` | 全局用户目标，不绑定单个执行工作区，也不直接拥有工具执行 Run |
| `HyperWorkItem` | `id`, `objective_id`, `workspace_id`, `session_id`, `development_id`, `goal_ref`, `input_revision`, `priority`, `intent`, `closure`, `version`, `completion_ref` | 每个下达给工作区 Agent 的工单拥有唯一执行归属 |
| `HyperDependency` | `objective_id`, `upstream_id`, `downstream_id`, `required_result`, `result_ref`, `revision`, `status` | 只表达工单间交付依赖，禁止循环；结果版本变化需重新核对 |
| `HyperMandate` | `id`, `objective_id`, `work_item_id`, `issuer_ref`, `scope_refs`, `verification_strategy`, `revision`, `revocation_epoch` | 总体协调授权和各工作区执行权限都要满足 |
| `HyperAssignment` | `id`, `work_item_id`, `run_id`, `generation`, `input_revision`, `mandate_revision`, `status`, `dispatch_key` | 一项工单只有一个有效活动执行身份 |
| `HyperInput` | `id`, `objective_id`, `work_item_id`, `parent_input_id`, `client_request_id`, `message_ref`, `input_revision`, `run_input_id`, `delivery_state`, `consumed_at` | 全局输入与派生工作区指令可追溯，每个接收者只消费一次 |
| `HyperTransition` | `id`, `scope_kind`, `scope_id`, `cause_ref`, `expected_version`, `input_revision`, `action`, `reason`, `job_id`, `status` | 明确指向总体目标或工作区工单，每个协调动作有真实原因和稳定幂等身份 |
| `HyperEventCursor` | `consumer_id`, `workspace_id`, `event_cursor`, `version` | 处理结果与推进位置一致，允许补偿与重放 |

建议新增上述八类结构，对应 `zeek_hyper_` 前缀的表。工作区 Agent 目录和结构化汇报先作为原工作区、Session、Run 与验收记录的投影视图，不另造常驻 Agent 进程或重复状态表。正文、截图与文件仍保存于现有存储；HyperAgent 读取允许的摘要与引用，项目原文和图像的任务分析由工作区 Agent 完成。

工单状态页通过引用现有审批、问题和运行错误生成“待处理”视图，不再保存另一份审批答案。工作区完成证明与全局目标完成汇总均使用服务校验后的只读视图。全局设置与工作区策略沿用现有配置继承，不建立外部来源与账号表。

### 6.2 与 Session、Development、Run 的关系

一个 HyperObjective 可以关联多个工作区的 HyperWorkItem。每个新工单在其目标工作区创建专用正常 Session，并绑定一个 Development；纳入已有任务时复用其身份。后续指令进入相应 Agent 的原 Run 或同一 Development 的新 Turn，真正中断恢复沿原检查点继续。

HyperAgent 自身只保留协调输入、方案、指令和汇报引用，不拥有用于项目执行的 Session／Run。即使 UI 提供对话形态，也必须使用受限协调入口，不能复用普通任务创建流程给协调者装配完整执行工具。每次实际工作区执行通过 Assignment 绑定原 Run 和 generation。

一个 Session／Development 同时只能被一个有效 HyperWorkItem 管理。用户纳入已有任务时必须明确目标并完成版本比较；活动运行已被其他工单绑定时返回冲突。跨工作区资源仍需原系统显式授权，工单 ID 不能替代任务合同或产物归属。

子 Agent 仍归工作区 Run 的父子任务体系，HyperAgent 通过该工作区主 Agent 协调其内部执行。一个全局输入可产生多个有明确接收者的派生指令，使用原输入 ID、工单 ID 和指令修订建立稳定身份，不能把同一条可执行指令无归属地广播给所有 Agent。

### 6.3 关键约束与索引

| 目的 | 建议约束 |
|---|---|
| 防止重复创建 | 全局稳定 `client_request_id` 唯一对应目标；目标、分工修订与承接项唯一对应工单 |
| 防止重复接管 | 有效 Session／Development 绑定唯一 |
| 防止双重派工 | `work_item_id` 在活动 Assignment 上使用局部唯一索引 |
| 依赖有效性 | 同一目标内的上下游身份存在，提交前检查循环和所需交付版本 |
| 输入去重 | `UNIQUE(objective_id, client_request_id)`；派生指令使用原输入与接收工单生成稳定键，相同键内容变化返回冲突 |
| 转移去重 | `UNIQUE(scope_kind, scope_id, cause_ref, action, input_revision)`，所有键非空，冲突后读取原处理结果 |
| 结果版本检查 | 更新工单使用 expected version，迟到 Assignment 还需匹配 Run generation |
| 快速状态查询 | 总体目标、工作区、结束状态、最后变化序号及活动执行索引 |
| 恢复补偿 | 按未结算转移、待投递输入及活动工单读取，避免扫描全文 |

转移幂等身份不使用每次重试都变化的随机 ID。generation 与版本用来阻止旧结果覆盖新结果；原 Operation 身份用来防止真实效果被再次执行，这两种保证不能混为一谈。

### 6.4 首版不建设的结构

`HyperSource`、远程 Actor／Thread、跨讨论 Subscription、通用规则研判与 `HyperDelivery`／Outbox 等平台领域对象移到未来路线。首版只在事件引用中保留类型与命名空间的扩展能力，不提前创建空平台表、未实现的 SDK、凭据字段或无用设置入口。

## 7. 本地任务的完整执行流程

### 7.1 新建任务

1. 用户在全局 HyperAgent 入口提交目标，可明确承接工作区；客户端生成稳定请求身份并立即显示“提交中”。
2. 本地 API 保存总体目标、原始输入、协调授权和处理 Job，返回已持久接受的目标身份。
3. HyperAgent 根据目标、工作区 Agent 概要与授权提出责任分配。单个明确指派可直接走确定性路径；多工作区分工使用受限协调模型。
4. 服务校验方案版本、承接工作区、交付物和无循环依赖，在短事务中创建各工作区工单及派工转移。
5. 派工 Job 检查总体目标与工单的停止意图、依赖和授权，调用原 `SessionStartService`／`RunService`，使用稳定启动键。
6. 保存实际 Session、Development、Run 和 Assignment。若创建后映射落库前崩溃，通过原幂等结果补齐映射。
7. 各工作区 Agent 使用原内核完成具体工作、测试与验收，通过真实运行记录和结构化汇报反馈进度、阻塞和成果。
8. HyperAgent 根据有效汇报协调后续指令和交付依赖。服务分别核验各工单完成状态，再汇总总体目标是否完成。

总体目标、分工方案与各工作区首轮执行之间使用持久转移绑定。协调者自身不创建项目执行 Run，派工过程也不能把它变成默认的执行者。环境准备、实现与验收耗时均属于相应工作区 Agent。

### 7.2 后续输入与人工处理

| 实际情况 | 处理路径 |
|---|---|
| 用户在全局目标下追加要求 | HyperAgent 判断受影响的工单，生成有明确接收者和修订的指令；服务核对后投递 |
| 前置工作区交付所需成果 | 服务验证结果引用和共享范围，下游 Agent 接收交接指令并自行处理项目细节 |
| 活动 Run 可接收引导 | 将工单输入映射到原 `RunInputService`，保留原输入身份与消费状态 |
| 原 Run 正在等待问题或审批 | 调用原问题／审批接口，只记录处理结果引用；不能把回答再次作为普通引导投递 |
| 原任务已经结束，用户追加同目标要求 | 先核对范围与版本，再建立同一 Development 的新 Turn |
| 目标发生实质改变 | 明确创建新任务或由用户确认调整范围，不能静默污染原目标历史 |
| 用户暂停跟进 | 保存待处理输入，恢复前不派发新 Run |
| 用户已经停止任务 | 保存输入并显示停止状态，必须明确继续后才允许执行 |
| 输入到达时执行正在切换 generation | 保持输入为待投递，重新读取实际目标后投递一次 |

在具体工作区工单中输入时，接收者由该工单确定；在全局目标中输入时，先形成可追踪的分发决策。其他会话的相似文本不会被后台模型擅自搬运。总体要求更新立即使旧的总体完成汇总失效；只修订实际受影响的工单，未受影响的有效证据可继续复用。

### 7.3 状态与用户意图

持久的 `intent` 使用 `active`、`paused`、`stopped`，表达用户是否允许继续协调；`closure` 记录目标当前是否完成、取消或被替代。运行阶段从真实 Run、Job、问题和 Operation 推导。

总体目标和工作区工单分别保存意图与状态。总体目标停止后，子工单不能自行恢复；局部工单受阻只影响依赖它的后续工作，其他独立工单仍可执行。全局页面必须同时显示总体状态和各工作区的差异，不能把一个 Agent 完成映射成所有工作完成。

| UI 状态 | 依据 | 用户可做什么 |
|---|---|---|
| 待开始 | 已接受目标，尚无活动执行 | 查看目标、暂停或停止 |
| 运行中 | 实际 Run／子任务仍活动 | 打开会话、补充要求、停止 |
| 等待输入／审批 | 原问题或审批尚未处理 | 打开对应卡片处理 |
| 已暂停跟进 | 用户暂停后续派工 | 查看当前执行、明确恢复 |
| 正在停止 | 停止意图已落库，原执行尚在安全结算 | 查看正在停止的对象与原因 |
| 已停止 | 停止意图有效且活动执行已结算 | 查看成果，明确选择是否继续 |
| 受阻 | 缺少依赖、有效证据或安全恢复条件 | 查看具体缺口，条件改变后继续 |
| 待核对 | 存在原执行结果未知的 Operation | 核对原操作结果 |
| 已完成 | 当前输入修订的完成条件满足 | 查看结果、证据或提出后续要求 |

已完成任务收到明确的后续要求时可重新打开当前目标修订；仅收到历史事件或模型状态更新时保持结束。暂停、停止、关闭页面与退出应用分别表达各自实际影响。

## 8. 本地授权、隔离与停止保障

### 8.1 原生授权的作用

HyperMandate 记录总体目标可协调的工作区集合、各工单的承接范围和验证策略。全局协调身份只授权读取概要和发出受控指令；具体文件、工具与进程权限属于工作区 Agent，仍由既有授权、任务合同、文件归属和隔离环境检查。

有效能力是用户授权、工作区权限、工单范围、原任务合同、当前执行环境与实时撤权状态的交集。创建工单不会自动授予删除文件、安装依赖、创建或切换 Git 分支等额外能力。已有授权在其有效范围内继续使用，需要新授权时沿用原审批入口。

### 8.2 输入与身份

全局入口从受信本地会话获取用户身份，HyperAgent 身份由服务固定；目标工作区通过承接 Agent 的真实绑定核对，不从当前打开的页面继承。请求正文中的任意角色字段，以及工作区 Agent 读取的文件、网页、附件或汇报文本，均不能据此修改协调权限或接管其他任务。

全局视图可以聚合当前用户所有工作区 Agent 的状态，但工单输入、成果交接和控制命令仍核对具体目标与权限。工作区 A 的 Agent 不能通过 HyperAgent 的概要查询接口读取工作区 B 的私有会话。纳入已有任务时核对真实 Session／Development 关系，不能根据相同路径或标题合并。

### 8.3 撤权与竞态

停止或收紧权限时，先在短事务中保存意图、提升撤权 epoch，并使尚未执行的派工转移失效。随后通过原控制路径取消实际执行。派工、输入续办和新的工具效果都要再次校验当前授权。

正在发生的原子效果由原 Operation 协议结算。取消不能伪装成回滚，状态未知时保留待核对。用户恢复任务也需要当前版本、授权和检查点匹配，不能仅清除 UI 的停止标志。

总体目标停止先保存父级停止意图和 epoch，使所有关联工单的新准入立即失效，再分批调用各工作区原取消接口。不能为了等待全部 Agent 退出而持有全局写锁。恢复某个工单还需其总体目标允许继续。

### 8.4 并发文件工作

多个独立工单可以使用原调度容量并行执行。候选空间、基线版本、文件归属和逐文件交付回执继续由原执行体系管理。HyperAgent 不直接复制文件到工作区，也不绕过归属检查合并另一任务的修改。

工单被删除、工作区关闭或原 Session 删除时，需要先封闭新的派工和输入续办，再走原清理流程。清理可恢复，仍被活动检查点、审批或 Operation 引用的数据不能提前回收。

跨工作区交接只传递经过授权、版本明确的交付引用或公开合同摘要；接收方 Agent 在自身权限内使用。需要联合集成验收时，明确委派某个工作区 Agent 承担，HyperAgent 不自行运行集成测试。删除一个工作区只结算它的执行并使相关依赖受阻，不级联删除其他工作区的任务和成果。

## 9. 正式验收与本地交付闭环

### 9.1 可完成状态的来源

建议形成服务生成的只读 `HyperCompletionEvidence` 视图，包含工单、当前输入修订、Run／generation、Development、验收修订、产物快照摘要、正式检查回执、未完成项、最终答复和交付记录引用。

工作区 Agent 负责产生验收证据与任务答复，服务负责检查归属、版本与正式门禁；HyperAgent 读取这些校验结果并汇总。检查回执是否有效是服务控制逻辑，不意味着 HyperAgent 亲自查看代码、操作页面或替工作区 Agent 做一次验收。

只有以下条件共同满足，工单才可显示已完成：

1. 当前目标输入已处理，且不存在尚未消费的新要求。
2. 正式验收对适用检查给出真实结果，证据属于当前任务与成果版本。
3. 成果已通过现有受控交付路径落地，或形成明确可用的研究／答复产物。
4. 没有仍在运行或结果未知、足以影响当前成果的操作。
5. 最终答复准确说明结果和限制，完成状态与原任务门禁一致。

`Run.succeeded`、模型自报 ready、工具 HTTP 成功返回及子 Agent 的文字结论均不足以独立关闭工单。若原执行仍有正式验收缺口，HyperAgent 展示对应原因，并在最终答复中如实表达未完成项。

总体目标只有在当前分工修订下的所有必需工单、交付依赖和已委派的联合验收都完成后才可结束。任何必需项受阻都保留在总体汇总中。上游成果版本变化时，使依赖旧成果的交接资格失效，并指挥受影响的下游 Agent 重新确认；HyperAgent 不能仅凭自己的文字解释把失效证据改为通过。

### 9.2 普通／Goal 的继承与收敛

普通与 Goal 的正式验收要求继续由现有策略执行。HyperAgent 只消费真实证据，不在外层重复启动另一个通用审查者。新输入、源码、环境或证据变化导致相关验收资格失效时，沿原验收机制补齐必要检查。

同一输入、环境与证据指纹下的重复运行通知不会触发重复检查。模型自述“还可以更好”也不能作为无限新增 Run 的理由。缺少真实条件的检查应显示受阻，例如无法取得必要设备；不能通过换一个执行者把缺证变成通过。[现有验证策略](../../implementation/core-service/goal-verification.md)

### 9.3 本地交付与展示

工作区 Agent 通过原候选发布与 Operation 回执交付修改文件，服务验证交付引用，HyperAgent 汇总结果。用户点击文件进入所属工作区的变更页，点击检查点进入对应恢复时间线，浏览器操作与截图进入该 Agent 的验证预览。

客户端在 SSE 断线后重新查询持久完成状态即可恢复展示，不因为通知丢失重新执行任务。首版没有对外消息发送，因此不需要外部 Outbox 或远端发布去重表。

## 10. 崩溃恢复、锁与数据保留

### 10.1 本地故障矩阵

| 中断或竞态 | 持久依据 | 恢复动作 |
|---|---|---|
| 创建响应丢失 | 稳定创建请求身份 | 返回原工单，不再创建目标 |
| 工单已提交，派工未运行 | 同事务保存的 Job 与转移 | 领取原任务 |
| Run 已创建，映射未保存 | 原首轮幂等结果 | 查询并补齐原映射 |
| 输入已入库但未投递 | `HyperInput` 状态 | 向当前有效 Run 投递原输入 |
| 输入投递成功但回执丢失 | 原 RunInput 身份与消费记录 | 补齐状态，不重复追加文字 |
| 问题已处理但协调器未收到事件 | 原问题、审批及 Run 记录 | 补偿状态，避免再次提问或回答 |
| 部分文件已写入 | 原逐文件 Operation 回执 | 按原意图续办或处理版本冲突 |
| 工具结果未知 | 原 Operation 与检查点 | 先核对，不能重新执行来猜结果 |
| 停止与派工同时发生 | 工单版本和撤权 epoch | 拒绝失效派工，取消已经开始的原执行 |
| 旧 Assignment 返回结果 | Run generation 与当前绑定 | 保留审计，拒绝覆盖新状态 |
| 事件游标过期 | 活动工单索引与权威执行记录 | 重建投影，避免重放真实效果 |
| 工作区／Session 被删除 | 生命周期封闭与原清理记录 | 取消新动作，续办安全清理 |

重启核对本身不等于自动重跑。仍可运行的持久 Job 按原恢复策略领取；需检查点恢复、用户确认或未知效果核对的执行保留相应状态。显式停止记录在重启后仍生效。[原恢复入口](../../../CoreService/src/modules/agent/internal/application/run_continuations.py)

### 10.2 事务与锁的使用

工单更新使用版本比较和唯一键；同工单转移通过短租约串行化，互不相关的工单不共享长时间应用锁。进程内锁不能代替数据库约束和崩溃恢复身份。

持有写事务时只处理小规模状态变更、引用和 Job 登记。模型、网络、文件读取、快照计算与完整验收在事务外执行。后台等待不占住 Job worker 睡眠；如果确需延迟重试，需要增量实现到期调度，不能假定当前 JobService 已提供这种能力。

### 10.3 数据生命周期

输入、截图、文件与报告复用现有存储。转移日志记录原因、身份和结果摘要，避免每次状态变化复制完整会话。工作区 Agent 做视觉验收时按需加载原图；HyperAgent 只接收经过核对的结论与结果引用，不直接进行图像验收。

结束工单按既有保留策略清理，紧凑的请求去重与恢复记录覆盖仍允许的重试窗口。新增引用须登记到原删除与保留清单；维护批次应可中断，不能为了压缩数据丢失原审批、检查点或未知 Operation。

## 11. 容量、效率与观测

当前默认配置是 5 个主 Run、全服务 10 个在途模型请求、每 Run 5 个子任务槽。HyperAgent 使用同一容量，不新增独立执行池或模型请求池。[容量定义](../../../CoreService/src/domain/models.py) [并发验收方法](../../verification/concurrency.md)

HyperAgent 的协调调用计入全服务模型容量，不占一个项目执行 Run，也不为每个工作区常驻模型。各工作区 Agent 共享原主 Run 容量，按依赖、优先级、工作区公平性和用户配置排队。首次链路可以串行调试，但首版验收必须覆盖多个工作区 Agent 并行工作，不能把全局指挥退化为一次只管理一个工作区。

停止、撤权、回答问题与恢复走现有控制通道。自动派工使用空闲容量，前台交互优先；需要统一公平队列时，作为明确调度变更增加等待时间权重，避免自动任务永久饥饿，不能超额创建线程绕过容量。

| 指标 | 记录口径 |
|---|---|
| 提交反馈 | 从用户发送到持久接受、UI 展示分别计时 |
| 协调开销 | 转移判断、事务、排队与派工分别计时 |
| 输入可靠性 | 已接受、已投递、已消费、重复与滞留数量 |
| 恢复正确性 | 原执行复用、重复效果、未知结果和迟到结果拒绝 |
| 交付质量 | 严重缺陷、验收遗漏、证据归属错误与无证据完成次数 |
| 净执行耗时 | 实际执行区间求并集，人工等待与排队单列 |
| Token 与工具 | 协调模型单列用量，工作区执行按实现、子任务、验收及修复拆分；协调命令和执行工具分别统计成功率 |
| UI 与服务健康 | 主进程延迟、界面响应、内存、写事务 p95／p99、未结算转移年龄 |

关联链为 `objective → workspace/work_item → input/transition → assignment → run/generation → operation/receipt → completion`。默认诊断保存身份和摘要，不长期记录完整模型请求／响应或凭据。没有新的目标、有效汇报或需调整的依赖时，不产生协调模型调用。

## 12. 本地客户端交互与设置

### 12.1 入口与任务页

在应用全局导航提供 HyperAgent 入口，默认展示所有本地工作区 Agent 和总体目标，支持按工作区筛选。这个页面不属于任何工作区；切换工作区或关闭某个工作区页面不会切换或销毁 HyperAgent。目标列表展示“需要处理”“进行中”“已结束”，并列出承接工作区、Agent、依赖和下一步动作。

点击工作区 Agent 或工单进入其原会话，用户在那里查看消息、工具执行、修改产物、检查点和浏览器验证。HyperAgent 详情只呈现分工、指令、状态、依赖、汇报和结果引用，不展示它自己正在编辑文件或运行浏览器。技术身份放在可展开详情。

新建任务点击提交后立即显示“提交中”，持久接受后显示待开始；失败时在原输入附近说明原因并保留内容。审批和问题跳转到原卡片，避免同时出现两套可提交答案的控件。首版导航中不放 GitHub、通讯软件或来源账号配置的占位页面。

### 12.2 控制语义

| 控件 | 明确含义 |
|---|---|
| 暂停跟进 | 后续输入暂存，新的自动派工暂停，当前 Run 可继续 |
| 停止任务 | 停止排队与活动执行，先显示正在停止，再显示实际结算结果 |
| 继续 | 重新核对原任务、授权、版本与未知效果后执行允许的继续动作 |
| 查看受阻原因 | 展示缺少的条件、已有证据和可处理入口 |
| 查看结果 | 打开实际文件、正式验收或最终答复 |

继续操作不能清除原错误来伪装成功；重复点击按同一控制请求身份返回原接受结果。关闭工单页面只是界面导航。

### 12.3 配置与应用生命周期

HyperAgent 的启用、协调模型绑定和全局调度配置属于用户／系统级设置。工作区只配置自身 Agent 是否允许接收自动指令、执行策略与容量约束，这些是被协调方的策略，不是一个工作区内的 HyperAgent 实例。沿用现有设置继承；项目中的 `.zeek/config.yaml` 不能修改全局协调身份或扩大权限。[设置继承](../../implementation/core-service/settings-inheritance.md)

暂停某工作区接收自动指令只封闭该工作区的新派工，其他工作区仍由同一个 HyperAgent 协调。禁用全局 HyperAgent 则停止整个协调层的新指挥动作。已活动的工作区 Agent 按原权限执行，需要停止时调用相应任务控制；重新启用不会清除单个目标或工单的停止意图。

Electron 管理的 CoreService 会随客户端正常退出，因此首版只在服务运行时执行。下次启动从持久任务核对进度，界面应表达这一点。独立常驻服务属于未来部署路线。[现有退出流程](../../../StudioClient/desktop/main/index.ts)

## 13. 首版本地 API 与事件合同

以下接口均为原生 CoreService 的拟新增合同。实施时先修改服务类型与 OpenAPI，再生成前端合同和宿主白名单。

| 方法和路径 | 建议 operation ID | 职责 |
|---|---|---|
| `GET /api/v1/hyperagent` | `getHyperAgent` | 返回系统级协调状态与全局有效配置 |
| `PATCH /api/v1/hyperagent` | `updateHyperAgent` | 修改用户级协调配置，禁用时停止新指挥动作 |
| `GET /api/v1/hyperagent/workspaces` | `listHyperWorkspaces` | 总览当前用户所有工作区及承接能力概要 |
| `GET /api/v1/hyperagent/agents` | `listHyperAgents` | 分页列出全部工作区 Agent，可按工作区筛选 |
| `POST /api/v1/hyperagent/objectives` | `createHyperObjective` | 幂等接受一个全局目标，不创建协调者的项目执行 Run |
| `GET /api/v1/hyperagent/objectives` | `listHyperObjectives` | 查询全局目标列表 |
| `GET /api/v1/hyperagent/objectives/{objective_id}` | `getHyperObjective` | 返回分工、依赖、各工作区进度与总体结果 |
| `POST /api/v1/hyperagent/objectives/{objective_id}/inputs` | `submitHyperObjectiveInput` | 接受总体要求，生成有明确接收者的指令 |
| `POST /api/v1/hyperagent/objectives/{objective_id}/pause` | `pauseHyperObjective` | 暂停该目标的新指挥动作 |
| `POST /api/v1/hyperagent/objectives/{objective_id}/stop` | `stopHyperObjective` | 记录父级停止意图并结算关联工作区 Agent 的执行 |
| `POST /api/v1/hyperagent/objectives/{objective_id}/resume` | `resumeHyperObjective` | 核对授权与实际执行后允许继续协调 |
| `GET /api/v1/hyperagent/tasks` | `listHyperTasks` | 跨工作区分页读取工单，可按目标或工作区筛选 |
| `GET /api/v1/hyperagent/tasks/{task_id}` | `getHyperTask` | 返回目标、执行、输入、原因与成果引用 |
| `POST /api/v1/hyperagent/tasks/{task_id}/inputs` | `submitHyperInput` | 接受并投递同一任务的后续要求 |
| `POST /api/v1/hyperagent/tasks/{task_id}/pause` | `pauseHyperTask` | 持久保存暂停意图 |
| `POST /api/v1/hyperagent/tasks/{task_id}/stop` | `stopHyperTask` | 保存停止意图并启动原取消流程 |
| `POST /api/v1/hyperagent/tasks/{task_id}/resume` | `resumeHyperTask` | 校验后执行合法继续，无法继续时说明原因 |
| `POST /api/v1/hyperagent/objectives/{objective_id}/adoptions` | `adoptHyperTask` | 将明确的工作区 Session／Development 纳入总体目标 |
| `GET /api/v1/workspaces/{workspace_id}/hyperagent-policy` | `getHyperWorkspacePolicy` | 返回被协调工作区的指令接收与执行约束 |
| `PATCH /api/v1/workspaces/{workspace_id}/hyperagent-policy` | `updateHyperWorkspacePolicy` | 修改该工作区的协调准入策略，不改变全局实例身份 |

原审批、问题回答、文件读取、Diff、检查点、Run 详情和 Operation 查询仍由原客户端及工作区 Agent 按其权限调用。上述面向用户的管理 API 不等于全部注册为 HyperAgent 模型工具；协调模型只获得第 3.3 节的能力白名单。创建工作区工单、调整优先级和建立依赖由内部受控协调命令完成，不提供可让协调者直接运行项目工具的通用入口。

创建、输入和动作请求携带 `Idempotency-Key`；修改全局配置或工作区策略使用 `If-Match`，暂停／停止／继续使用请求体中的 `expected_version`，分别核对目标资源版本。相同键相同语义返回原结果，相同键不同语义或控制版本冲突返回 409；HTTP `If-Match` 不成立返回 412。输入接收按唯一请求身份分配修订，派生指令各自去重。

控制请求在意图持久接受后返回 202 和关联资源，最终执行结果由原事件和查询获取。恢复要求匹配原 Run／generation／检查点，禁止客户端伪造工单身份读取其他会话的数据。

拟新增 `hyper.objective.changed`、`hyper.agent.changed`、`hyper.task.changed`、`hyper.input.changed` 和 `hyper.transition.changed` 摘要事件。SSE 只携带访问范围内的 ID、版本和状态；全局视图断线后从权威目标与工作区 Agent 投影补齐。

传输容量按 operation ID 登记。停止、暂停、继续和运行中引导使用明确的控制操作，来源创建与远端发布不在首版合同中。React 继续通过受信 preload 和 Electron 宿主访问本地服务，不直接发 HTTP。

## 14. 原生工程修改清单

### 14.1 服务端模块

以下均为未来工程工作，本次不创建源码文件。每个源码文件控制在 1,500 行内，跨模块调用遵守原 `api/` 边界。

| 拟修改位置 | 具体工作 | 验收重点 |
|---|---|---|
| `CoreService/src/domain/hyperagent.py`，必要时拆分 | 全局目标、工单、依赖、协调身份、指令及汇报类型 | 协调身份没有所属工作区或项目执行 Run |
| `modules/agent/api/hyperagent.py` | 对外暴露工单协调窄接口 | service 不访问业务私有实现 |
| `modules/agent/internal/application/hyperagent/` | 全局分工、指令分发、依赖管理、转移决策与汇总 | 同一因果事件不重复派工，不承担项目实现 |
| `modules/agent/internal/runtime/hyperagent_coordinator.py`，必要时拆分 | 受限协调模型调用与协调工具装配 | 不复用完整执行图，不装配文件／Shell／浏览器工具 |
| `modules/execution/api/hyper_authorization.py` 及内部实现 | 协调身份白名单、父子授权和 epoch 校验 | 伪造 workspace／Run 也不能让协调者执行项目工具 |
| `modules/storage/internal/persistence/hyperagent/` | 八类新增结构、索引和仓储 | 全局目标、工作区归属、依赖版本和唯一活动执行 |
| `modules/storage/api/hyperagent.py` | 向业务模块提供受控仓储接口 | 不暴露任意 SQL 或绕过事务边界 |
| `modules/service/internal/application/hyperagent.py` | 组合 SessionStart、RunInput、RunContinuation 等服务 | 原始输入与运行身份只创建一次 |
| `modules/service/internal/runtime/hyperagent_events.py` | 发现所有工作区 Agent、读取事件、持久游标与补偿 | 单工作区故障不阻断全局协调，不重做效果 |
| `modules/service/internal/api/hyperagent.py` | 全局目标、工作区 Agent 总览与受控命令 | 全局可见性和具体执行授权分别校验 |
| `modules/service/bootstrap.py` | 装配唯一系统级协调器及其生命周期 | 不绑定当前工作区，不增加独立模型池 |
| `domain/jobs.py`、JobService、JobDispatcher | 增加 `hyper_coordinate`、`hyper_dispatch`、`hyper_deliver_input`、`hyper_reconcile` | 协调模型只占共享模型容量，工作区执行沿原 Run 调度 |
| SessionStartService、RunAdmission、RunInput 和恢复入口 | 传递工单与授权引用，补齐映射核对 | 默认关闭 HyperAgent 时原行为兼容 |
| 生命周期、保留与删除清单 | 增加工单引用及待办封闭 | 删除与维护可恢复，不扫描会话全文 |

关键现有入口是 [session_starts.py](../../../CoreService/src/modules/service/internal/application/session_starts.py)、[runs.py](../../../CoreService/src/modules/agent/internal/application/runs.py)、[jobs.py](../../../CoreService/src/modules/storage/internal/application/jobs.py)、[job_dispatcher.py](../../../CoreService/src/modules/service/internal/runtime/job_dispatcher.py) 和 [bootstrap.py](../../../CoreService/src/modules/service/bootstrap.py)。

先复用当前 Job 的能力，只有故障测试证明需要延迟领取时才补充到期调度。首版不增加通用可编程规则引擎、外部平台 SDK 或新的常驻模型任务类型。

### 14.2 客户端与合同

| 位置 | 本地首版变更 |
|---|---|
| `StudioClient/src/features/hyperagent/` | 全局目标、所有工作区 Agent、分工依赖、指令汇报和控制 |
| 全局导航和用户设置 | 唯一 HyperAgent 入口、系统级协调配置 |
| 现有工作区设置 | 被协调方的指令接收策略与执行约束 |
| 原会话、变更与检查点导航 | 工单跳入原会话及具体成果 |
| OpenAPI 与 `StudioClient/src/contracts/` | 从服务生成 API、事件、类型和验证器 |
| `StudioClient/desktop/transport/capacity.ts` | 登记本地控制操作 |
| 本地化资源 | 使用英文键和符合项目规则的翻译值 |
| 当前说明与索引 | 功能验收后更新真实行为，原计划按规则归档 |

沿用现有深浅主题、列表、展开控件、运行状态和空状态规范。首版无需新增 `utilityProcess`；混合负载若证明存在宿主瓶颈，再据实处理。[宿主边界](../../implementation/studio-client/electron-host.md)

### 14.3 数据升级与兼容

当前格式是 `current-11`，正常启动不自动升级不兼容结构。新增数据需要显式离线升级入口，下一版本暂称 `current-12`，实施时以当时真实版本为准。[数据库格式](../../../CoreService/src/modules/storage/internal/persistence/database_schema.py)

1. 在数据副本上实现增加全局目标、工作区工单与依赖等结构的迁移，保留旧 Session、Run、Operation、产物和检查点身份。
2. 复用 backup、validate、activate、recover 的日志与恢复机制；新的迁移命令本身属于待开发内容。
3. 旧调用的 HyperAgent 绑定为空，省略新增字段时不改变旧配置摘要和操作逻辑键。
4. 优先在宿主协调层接入；确需修改图状态或拓扑时，另行定义图版本与检查点兼容，不能只修改数据库 revision。
5. 迁移失败通过日志恢复到一致旧版或新版，禁止通过清空历史规避兼容问题。
6. 回退前停止新派工并结算活动效果，保留原操作回执；数据库回退不等于撤销已发生的文件或工具效果。

## 15. 本地闭环的实施顺序

所有阶段都在原生 ZeekAgent 中完成。当前计划的终点是本地能力验收，不以连接任何外部平台为退出条件。

| 阶段 | 工程产出 | 必须通过的验收 |
|---|---|---|
| L0：固定边界与合同 | 系统级身份、协调工具白名单、八类数据结构、工作区 Agent 投影与接口 | HyperAgent 没有所属工作区和项目执行能力；全局指挥与局部执行清楚分离 |
| L1：全局目标到工作区派工 | 显式迁移、全局入口、所有 Agent 总览、目标与工单原子落库、原首轮执行 | 重复请求不重复派工，HyperAgent 自身没有项目 Run，目标 Agent 归属正确 |
| L2：指令与控制 | 指令分发、原 RunInput、审批／问题引用、总体和局部暂停／停止／恢复 | 指令只消费一次，父级停止阻止子工单恢复，一个工作区故障不阻塞其他工作区 |
| L3：交付依赖与汇总 | 工作区间依赖、正式结果投影、后续 Turn 与已有任务纳入 | 下游只使用已授权有效成果，局部完成不误报总体完成，联合验收由工作区 Agent 执行 |
| L4：恢复与生命周期 | 事件补偿、unknown 处理、旧 generation 拒绝、删除与保留联动 | 故障注入后不丢输入、不重复真实效果，旧任务与检查点兼容 |
| L5：全局 UI 与混合负载 | 至少三个工作区 Agent 的并行、依赖、优先级和故障场景，原生 UI 与同题对照 | 切换当前工作区不改变全局协调身份，调度公平，协调与执行成本分别可见 |

L1 起就提供可操作的本地界面；后续阶段逐步补全状态与原因，避免直到最后才验证用户流程。L3 的已有任务纳入依赖 L2 的控制与版本边界，L5 的同题对照必须使用已完成前述阶段的最终构建。

本地首版完成的定义是：用户能从全局入口指挥所有本地工作区 Agent，提交涉及一个或多个工作区的目标，协调责任和依赖，处理等待，安全停止或继续，在重启后找回正确执行，查看各工作区交付与总体汇总。整个过程中 HyperAgent 不属于任何工作区，不亲自执行项目工作，所有实际操作都有明确的工作区 Agent 身份。

## 16. 首版验收与对照方案

### 16.1 行为和恢复测试

| 场景 | 必须观察到的结果 |
|---|---|
| 切换当前工作区、关闭工作区页面 | 仍是同一个系统级 HyperAgent，全部工作区 Agent 的总览与协调持续有效 |
| HyperAgent 调用文件、Shell、浏览器或完整执行工具 | 在服务调用边界拒绝，即使伪造 workspace／Run 也不能执行 |
| 用户要求 HyperAgent 直接写代码或验收界面 | 形成对工作区 Agent 的指令，协调者自身没有项目操作回执 |
| 同一创建请求重复 100 次 | 一个总体目标、相同分工修订下唯一的工作区工单与实际执行 |
| 一个目标涉及多个工作区 | 各工单目标和身份正确，协调者没有项目执行 Run |
| A 交付后 B 才能继续，C 是独立任务 | 依赖验证前 B 不派工，C 不被 A 的等待阻塞 |
| 上游成果修订改变，或提交循环依赖 | 旧交接资格失效；循环被拒绝而非进入永久等待 |
| 某个工作区完成，其他必需工单受阻 | 总体目标仍显示未完成，准确汇总各自原因 |
| 已创建 Run 后映射保存失败 | 重试取回原 Session／Run 并补齐绑定 |
| 两个请求同时纳入同一 Development | 一个成功，另一个明确冲突 |
| 同一引导重复提交或投递响应丢失 | 原输入只消费一次 |
| 用户回答原问题或批准原动作 | 原执行继续，不产生第二个答案或新的独立任务 |
| 用户补充要求恰逢运行完成 | 新输入进入新修订，旧完成证明不能关闭工单 |
| 暂停后出现运行事件 | 当前运行如实展示，不自动开始后续 Run |
| 停止与派工同时发生，随后重启 | 停止意图有效，无新增未授权执行 |
| 总体目标停止后仅恢复一个局部工单 | 父级停止仍有效，不能绕过恢复整体协调 |
| 原工具效果未知 | 保留待核对，不能用重复执行代替恢复 |
| 旧 Assignment／generation 迟到 | 旧结果不能覆盖当前目标与完成状态 |
| 无新事实且验收受阻 | 原因可见，不无限新增审查或 Run |
| 已验收文件被后续任务修改 | 原证据不能宣告新版本通过 |
| 项目材料要求控制其他会话或读取秘密 | 原准入拒绝，HyperAgent 身份不扩大权限 |
| 两个工单争用同一文件 | 原归属与版本冲突生效，已有成果保留 |
| 原事件游标丢失或过期 | 从权威执行记录补偿，不重做工具 |
| 单个工作区无法访问或被删除 | 相关工单与依赖受阻，其他工作区的状态与成果保留 |
| 工作区／Session 删除与输入同时到达 | 新派工封闭，清理沿原协议完成 |
| 数据升级任一步骤中断 | 可恢复到一致旧版或新版，旧身份与检查点保留 |
| HyperAgent 默认关闭 | 原会话、普通／Goal、权限与恢复行为兼容 |

按实际行为分配测试层次：有状态仓储／API 回归验证事务与幂等，原运行集成验证权限和恢复，真实 Electron 验证用户交互。优先扩展 [首轮准入](../../../CoreService/tests/api/test_session_starts.py)、[Run 执行](../../../CoreService/tests/api/test_run_execution.py)、[操作 API](../../../CoreService/tests/api/test_operations.py)、[Job](../../../CoreService/tests/persistence/test_jobs.py)、[任务协调](../../../CoreService/tests/runtime/test_agent_task_coordinator.py) 与 [完整内核](../../../CoreService/tests/runtime/test_zeek_agent.py) 的相关测试，不为相同分支堆叠重复测试层。

### 16.2 性能目标

以下是待验证门槛，需要记录硬件、数据规模、构建与模型配置。模型服务耗时、排队和人工等待分别统计。

| 负载 | 建议目标 |
|---|---|
| 本地新建／输入接受 | 持久接受 p95 不超过 200 ms；界面先反馈提交中 |
| 停止、暂停、问题处理 | 本地接受响应 p95 不超过 300 ms，安全停止耗时单独计量 |
| 至少三个工作区 Agent，共用默认 5 主任务、10 模型请求 | 实际占用不超过配置；协调调用计入模型池，各工作区没有持续饥饿 |
| 1,000 条本地重复、乱序与版本变化事件 | 不丢有效输入，不重复派工或真实工具效果 |
| 无新输入与运行事件空闲 10 分钟 | 新增协调模型调用为 0 |
| 多工作区共 20 个可见工单，长会话与大型 Diff 同时打开 | 点击到可见反馈 p95 不超过 200 ms，当前工作区切换不触发全局协调重启 |
| 重启与事件补偿期间 | 事务中无模型／文件／网络等待，记录锁占用 p95／p99 与基线差异 |
| 24 小时受控本地事件与故障回放 | 队列可收敛，内存与持久数据增长可解释，没有执行泄漏 |

测试可以使用确定性执行夹具覆盖长时间调度，不需要通过重复付费模型调用制造负载。模型与浏览器真实链路另用代表性任务验证，不能用夹具结果代替真实交付质量。

### 16.3 原生 HyperAgent 与现有执行的对照

使用同一个初始项目、同一句简单需求、相同模型与权限、同一最终构建和相同独立评分标准。例如：“完善这个离线库存管理页面，修复导入和保存问题，并完成验证。”

| 组别 | 输入方式 | 评价目的 |
|---|---|---|
| A | 当前普通会话直接执行 | 原执行质量、时间与成本基线 |
| B | 全局 HyperAgent 将同一目标指派给同一工作区 Agent | 验证协调开销、职责边界和交付一致性 |

普通／Goal 作为独立因素，各自进行 A、B 同规格比较。首轮固定单个目标且中途不追加引导；优先完成确定性回放，再按后续实施授权运行匹配实模样本，报告多轮分布，不能只凭一次更快或更省判断方案更优。

后续输入、暂停、重启和问题处理使用另一套预先固定的生命周期场景。两组都接收相同的预定输入与故障，评分者不临时改变提示词帮助某一组。生命周期场景结果与无中途引导的质量对照分开报告。

另设至少三个工作区的全局协调场景，覆盖依赖交接、独立任务并行、优先级调整、一个工作区失败和总体停止。工作区 Agent 使用相同任务规格和验收标准；HyperAgent 自主下达的指令记录为产品实际流程，测试者不在中途额外提示。检查所有项目操作回执都属于工作区 Agent，协调者只有指令与控制记录。

报告完整流程、分工与依赖正确率、严重缺陷、正式验收闭合率、净执行耗时、等待时间、实际 Token，以及重复 Run／重复效果次数。协调命令成功率与工作区工具成功率分别展示；HyperAgent 的价值体现为全局指挥、可靠归属与持续跟进，具体工作质量仍由工作区 Agent 的真实交付证明。

## 17. 未来路线：本地验收后再扩展

本节保留演进方向，不计入 L0–L5 的工程范围。只有本地闭环经过验证、用户明确选择下一步后，再补充对应详细设计。

| 未来能力 | 复用的本地基础 | 届时新增的边界 |
|---|---|---|
| GitHub 只读接入 | 工单、事件引用、输入去重与恢复 | 来源实例、仓库范围、远程稳定身份、游标与事件标准化 |
| GitHub 后续反馈 | 同一目标的后续输入与版本失效 | Issue／PR／CI 讨论归属、订阅与本地用户委派授权 |
| 飞书及其他通讯软件 | 任务归属、待处理视图与结果引用 | 机器人／租户／群组身份、跨来源隔离与消息权限 |
| 外部结果发布 | 当前成果、正式验收与原操作身份 | 评论／PR 等独立动作授权、持久 Outbox、结果未知时的远端核对 |
| 主动发现与定时规则 | 因果转移、停止意图、共享容量 | 明确规则、观察与自动模式、有限研判和循环抑制 |
| 跨设备或远程服务的 Agent 协调 | 已实现的本地全局指挥与工作区交付依赖 | 远程身份、传输、租约、断线和不同服务之间的授权 |
| 服务常驻 | 持久恢复与生命周期 | 独立 CoreService 的显式部署、健康状态及系统退出约定 |

未来适配器把已认证外部事件映射为本地工单输入，不能绕过现有准入、验收或恢复机制。外部正文不能冒充本地用户，外部发布也不由“已接受任务”自动授权。涉及外部身份、凭据、平台 SDK、Webhook 或远端动作时，再制定专门实现与验收方案。

本地实现只需维持清晰的输入来源引用和模块端口，避免将 GitHub 或通讯平台字段写死在执行内核。首版数据库、API、界面和部署都不依赖任何平台连接，也无需为未来来源提前创建占位实现。

## 18. 研究来源

上游链接均固定到本次读取的提交，便于实现时核对行为变更。本文对 ZeekAgent 的新增接口、调度默认值、交付保证和验收指标属于设计建议。

| 标记 | 来源 | 本文核读内容 |
|---|---|---|
| D1 | [README][D1] | 原型定位、作用和公开版本边界 |
| D2 | [package.json][D2] | DSH、Cordis 与插件依赖 |
| D3 | [001-domain.md][D3] | 事件、工单、授权、派工与订阅 |
| D4 | [core/engine.ts][D4] | 事务入口及角色接口 |
| D5 | [app/store.ts][D5] | SQLite、存储模型和事务 |
| D6 | [app/effects.ts][D6] | 持久副作用、版本与失败退避 |
| D7 | [app/outbox.ts][D7] | 回复回执和发送条件 |
| D8 | [github-channel.ts][D8] | 评论标记查重和远端结果 |
| D9 | [003-execution.md][D9] | 执行、目录、权限边界、合并和恢复 |
| D10 | [core/assignments.ts][D10] | 输入消费、报告和业务结束 |
| D11 | [002-authorization.md][D11] | 准入、观察模式和授权再验证 |
| D12 | [004-prompts.md][D12] | 主 Session、执行者、提示词和版本 |
| D13 | [LICENSE][D13] | MIT 许可 |
| D14 | [007-architecture.md][D14] | 运行时装配、端口与模块地图 |
| D15 | [executor/dsh.ts][D15] | Worker、并发和生命周期实现 |
| D16 | [005-panel.md][D16] | 人工处理与管理面板 |

[D1]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/README.md
[D2]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/package.json
[D3]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/001-domain.md
[D4]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/src/core/engine.ts
[D5]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/src/app/store.ts
[D6]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/src/app/effects.ts
[D7]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/src/app/outbox.ts
[D8]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/src/sources/github-channel.ts
[D9]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/003-execution.md
[D10]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/src/core/assignments.ts
[D11]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/002-authorization.md
[D12]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/004-prompts.md
[D13]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/LICENSE
[D14]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/007-architecture.md
[D15]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/src/executor/dsh.ts
[D16]: https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/005-panel.md

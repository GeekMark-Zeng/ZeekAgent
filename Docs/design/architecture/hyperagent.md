---
status: planned
reviewed: 2026-11-17
---

# HyperAgent 设计与实施方案

本文定义 ZeekAgent 原生 HyperAgent 的能力边界、工程方案与验收标准。当前范围是本地工作区中的完整任务闭环：接收目标、调用现有执行内核、衔接后续输入、处理等待与中断、验证交付，并在重启后恢复任务归属和进度。

**实施顺序确定为本地闭环优先，采用 ZeekAgent 原生实现。** GitHub、飞书及其他通讯软件接入、远程派单与外部发布统一放在第 17 节未来路线，不作为首版的依赖、工程任务或发布条件。

HyperAgent 尚未实现。本文中的新增类型、接口、调度行为及性能门槛都是待实现设计；本次仅更新文档，不实施源码、数据库或客户端变更。“本地闭环”指任务管理与状态保存在本地服务中，模型调用和任务工具仍遵循用户已有的服务商与网络权限配置。

## 1. 定位与确定的实现路线

**HyperAgent 是 ZeekAgent 在本地工作区内的持续任务协调能力。** 用户提交一个目标后，它把目标与实际 Session、Development、Run、输入、产物及验收记录绑定，负责判断何时能派工、何时必须等待、如何安全继续，以及当前目标是否真正完成。

首版典型过程是：用户提出“完善这个离线库存管理页面并完成验证”，现有 Agent 实现并验收；遇到原生审批时保留等待状态；用户处理后继续；应用重启后重新核对原执行；用户随后补充同一目标的要求时，将输入送回正确任务，并对受影响的成果重新验收。编码、测试、浏览器操作和子任务协作都通过现有执行系统完成。

| 已确定的决定 | 工程含义 |
|---|---|
| 原生实现 | 在 Python CoreService、现有存储和 Electron／React 客户端内增加能力 |
| 复用完整 Agent 内核 | 每次实际执行仍由 `create_zeek_agent` 负责，通过现有 Run 准入与调度进入 |
| 首版以一个本地工作区为任务边界 | 工单只能绑定该工作区的会话、资源和执行身份 |
| 用户明确创建或纳入任务 | 首版不扫描全部文件、会话或系统活动来推断新目标 |
| 本地事件驱动 | 用户输入、问题处理和真实运行状态变化驱动协调，空闲时不调用模型轮询 |
| 普通／Goal 独立保留 | HyperAgent 管理任务生命周期，普通／Goal 决定单次执行的验收策略 |
| 外部连接留到未来 | 首版不建设外部来源账号、远程身份、Webhook、消息回投或远端发布队列 |

原生路线不引入 DSH／Cordis 运行时、独立 DSH 服务、第二套 Agent 图、独立模型适配层或另一套桌面客户端。上游原型用于理解持续任务协调机制；生产实现使用 ZeekAgent 自身的领域类型、模块接口和执行保证。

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
| Ticket 与 Mandate | 将任务和批准范围长期关联 | 本地工单绑定目标、执行身份和结构化授权引用 |
| 后续消息归属 | 同一问题回到原执行者 | 明确指定工单的输入进入对应 Run 或同一 Development 的后续 Turn |
| 协调与执行分工 | 协调层管理派工，执行者完成实际工作 | HyperAgent 管理生命周期，现有完整 Agent 负责实现与验收 |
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
| 完整 Agent 图 | [zeek_agent.py](../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py) | 执行实现、协调、验收、修复和最终答复 |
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

首版需要补齐的是跨运行的本地工单身份、协调转移记录、后续输入归属、明确的停止／继续意图、完成事实投影，以及对应客户端入口。已有执行服务承担的文件写入、模型调用、工具重试、审批和检查点能力继续由其原模块负责。

### 3.2 HyperAgent、主 Agent、子 Agent 与 Goal

| 层次 | 负责决定 | 不应重复承担的职责 |
|---|---|---|
| HyperAgent | 目标与执行如何绑定、何时允许开始或继续、如何处理输入和终态 | 不为每个运行事件重新分析代码或重复组织完整验收 |
| 当前 Run 的主 Agent | 理解任务、拆分工作、选择工具、委派、集成、修复和交付 | 不自行创建脱离服务准入的 HyperAgent 工单 |
| 子 Agent | 完成有明确合同、范围与交付物的子任务 | 不拥有其他工单或绕过父任务的文件归属 |
| 普通／Goal | 当前任务的验收投入、证据要求及收敛规则 | 不负责长期工单生命周期或扩大授权 |

当前 `TurnCreate.verification_strategy`、`VerificationPolicy` 和客户端 `GoalControl` 已支持普通／Goal。本方案按实际源码保留这些策略。[Run 输入](../../../CoreService/src/domain/runs.py) [策略类型](../../../CoreService/src/domain/verification_policy.py) [验证策略实现](../../implementation/core-service/goal-verification.md)

HyperAgent 创建任务时继承有效验证策略，后续调整必须由用户或已授权的配置动作产生可追踪修订。它不增加独立的“总验收 Agent”，也不通过压低 Token 上限或省略必要检查获得效率。性能改善应来自去重、正确恢复和复用有效证据。

## 4. 首版本地能力边界

### 4.1 必须形成的闭环

| 能力 | 首版行为 | 边界 |
|---|---|---|
| 接收目标 | 用户在本地客户端创建任务，指定当前工作区与验证策略 | 工作区必须存在且可访问；不从项目文本推断用户授权 |
| 绑定执行 | 创建专用正常 Session，绑定一个 Development 和后续 Run | 一个工单同时最多一个活动 Assignment |
| 使用现有执行能力 | 编码、分析、测试、浏览器验证、子任务与受控文件交付 | 每次调用继续经过原权限、隔离和任务合同 |
| 衔接后续输入 | 用户明确选择任务补充需求，服务将输入投递到正确执行 | 首版不根据主题相似度自动跨会话归并任务 |
| 等待人工处理 | 展示原审批或问题，处理后按原协议继续 | 不把问题答复复制成新的独立任务 |
| 暂停跟进 | 阻止新的自动派工与后续 Turn，保存待处理输入 | 已经活动的 Run 继续执行；需要中止时使用“停止任务” |
| 停止任务 | 持久记录停止意图，撤销排队动作，沿原取消路径安全结算 | 未完成安全停止前显示“正在停止”，不能假报已停止 |
| 重启核对 | 从持久身份核对已有 Run、Job、输入和操作结果 | 未知效果不重做；用户停止过的任务不自动启动 |
| 正式完成 | 核对当前输入、验收与成果版本，展示交付和未完成项 | 模型文本或单个 Run 结束不足以宣告工单完成 |
| 纳入已有任务 | 用户明确选择同工作区的 Session 与 Development | 冲突或多个目标不明确时不静默接管；首轮可先只支持新建 |

### 4.2 任务拆分与自动继续的范围

一个长目标可以在现有 Agent 内核中经历多个执行步骤和并行子任务。技术拆分与依赖仍由原任务计划和子任务合同表达，HyperAgent 页面可以引用这些记录，不再维护一套独立技术任务图。

跨 Run 的协调仅基于明确事实：用户提交新输入、原问题已解决、原审批已完成，或现有恢复协议确认原执行可继续。当前 Run 内的实现、修复与验收循环由内核负责。模型服务瞬时故障沿原重试机制处理；运行已失败、验收受阻或没有新事实时，工单显示具体原因，不能不断新建 Run 期待结果变好。

连续自动动作必须有原始授权、当前因果事件和有效转移记录。同一输入／证据／环境修订下，相同继续意图只能生效一次。活动 Run 仍存在时，HyperAgent 不能在其旁边建立第二个主执行来“加速恢复”。

### 4.3 首版之外的能力

GitHub、通讯软件、远程派单、Webhook、远端发布和多平台身份均进入未来路线。定时任务、后台全盘扫描、自动推断新需求、跨工作区协作、无人值守常驻与自我修改规则也不纳入本次本地闭环。

正常任务可以继续使用已经授权的工具，包括必要的网络访问。这里推迟的是 HyperAgent 新增的外部任务来源与交付渠道，不影响现有工具本身的权限定义。

## 5. 原生架构与调用边界

```mermaid
flowchart TB
  UI[现有客户端中的 HyperAgent 入口] --> Bridge[受信 Electron 桥]
  Bridge --> API[本地任务与控制 API]
  API --> Coordinator[HyperAgent 协调服务]
  RuntimeEvents[原运行事件与问题处理结果] --> Coordinator
  Coordinator --> State[工单 / 输入 / 授权 / 转移事务]
  State --> Jobs[现有 JobDispatcher]
  Jobs --> Admission[SessionStartService / RunService]
  Admission --> Runs[现有 RunDispatcher]
  Runs --> Kernel[create_zeek_agent]
  Kernel --> Workers[原主 Agent / 子任务 / 工具]
  Workers --> Evidence[产物快照 / Operation / 正式验收]
  Evidence --> Coordinator
  State --> Events[现有事件日志与 SSE]
  Events --> Bridge
  Bridge --> Views[原会话 / 变更 / 检查点 / 验证预览]
```

### 5.1 模块职责

| 模块 | 新增职责 | 调用方式 |
|---|---|---|
| `service` | 本地 API、事件订阅生命周期、组合装配与首轮会话创建 | 通过各模块 `api/` 或调用方窄端口 |
| `agent` | 本地工单协调、输入归属、转移决策和完成投影 | 使用现有运行、目标和质量服务 |
| `execution` | 工单授权引用、实时撤权、原效果与恢复准入 | 接入已有权限、Operation 与运行控制 |
| `storage` | 新增工单结构、短事务、唯一键、事件处理位置与查询 | 复用原业务数据库与 Job 机制 |
| 客户端 | 任务列表、原因与动作、跳转到原会话和结果视图 | React 通过既有受信桌面桥访问服务 |

现有模块依赖方向保持有效。首版无需新增平台适配器，也无需修改 `capabilities/web` 来实现本地接单。[模块边界](../../../CoreService/module-boundaries.toml)

### 5.2 协调器如何做决定

协调器首先读取事件对应的工单、当前版本、活动 Assignment、未处理输入及原执行事实，然后计算允许动作。请求创建、显式输入、停止、重复事件、运行状态变化和恢复核对都优先采用确定性规则。

业务需求的理解、计划与实现直接交给现有主 Agent。首版没有独立的常驻“路由模型”；后续只有在本地语义归属需求得到确认、确定性接口不足时，才评估有限的模型判断。模型建议始终需要经过相同版本与授权检查。

每次协调转移只在短事务内固定意图并排入 Job。创建执行、读取大产物、调用模型、启动浏览器及工具运行均在事务之外进行。后台处理提交结果时重新检查工单版本、授权修订和运行 generation。

### 5.3 事件订阅与补偿

订阅已有运行事件，把运行终态、问题处理和成果变更映射到对应工单。订阅位置持久保存，SSE 只用于通知客户端，不能成为后端协调事实的唯一来源。

事件游标过期或服务重启时，根据活动工单索引逐项读取权威 Run、Job、问题与 Operation 状态，重建投影。补偿过程不重新执行用户命令，不全量扫描所有会话正文，也不为历史事件逐条调用模型。

## 6. 最小数据模型与执行身份

### 6.1 首版新增持久对象

| 对象 | 核心字段 | 必须成立的关系 |
|---|---|---|
| `HyperWorkItem` | `id`, `workspace_id`, `client_request_id`, `session_id`, `development_id`, `goal_ref`, `input_revision`, `intent`, `closure`, `version`, `completion_ref` | 工单目标引用真实用户输入；执行绑定属于同一工作区 |
| `HyperMandate` | `id`, `work_item_id`, `issuer_ref`, `scope_refs`, `verification_strategy`, `revision`, `revocation_epoch` | 引用原权限和任务合同，记录用户允许的协调范围 |
| `HyperAssignment` | `id`, `work_item_id`, `run_id`, `generation`, `input_revision`, `mandate_revision`, `status`, `dispatch_key` | 一项工单只有一个有效活动执行身份 |
| `HyperInput` | `id`, `work_item_id`, `client_request_id`, `message_ref`, `input_revision`, `run_input_id`, `delivery_state`, `consumed_at` | 原输入只投递一次，保留收到、投递和消费的区别 |
| `HyperTransition` | `id`, `work_item_id`, `cause_ref`, `expected_version`, `input_revision`, `action`, `reason`, `job_id`, `status` | 每个协调动作有真实原因和稳定幂等身份 |
| `HyperEventCursor` | `consumer_id`, `workspace_id`, `event_cursor`, `version` | 处理结果与推进位置一致，允许补偿与重放 |

建议新增上述六类结构，对应 `zeek_hyper_` 前缀的表。正文、截图与文件仍保存于现有消息／产物存储，表内只保存必要引用与摘要。字段是首版设计草案，实施时按现有类型和状态值细化。

工单状态页通过引用现有审批、问题和运行错误生成“待处理”视图，不再保存另一份审批答案。完成证明作为服务校验后的只读视图，引用原验收与交付记录。Workspace 设置使用现有配置继承机制，不再建立通用外部来源与账号表。

### 6.2 与 Session、Development、Run 的关系

首版每个新 HyperWorkItem 创建一个专用正常 Session，并绑定其中一个 Development。后续反馈可以形成同一目标下的新 Turn／Run；真正的中断恢复沿原 Run 与检查点继续。每次调度建立 Assignment，包含 Run 和 generation。

一个 Session／Development 同时只能被一个有效 HyperWorkItem 管理。用户纳入已有任务时必须明确目标并完成版本比较；活动运行已被其他工单绑定时返回冲突。跨工作区资源仍需原系统显式授权，工单 ID 不能替代任务合同或产物归属。

子 Agent 仍归原 Run 的父子任务体系。首版不为每个子 Agent 额外生成 HyperWorkItem，也不让两个工单共同拥有同一条可执行用户输入。

### 6.3 关键约束与索引

| 目的 | 建议约束 |
|---|---|
| 防止重复创建 | 工作区与稳定 `client_request_id` 唯一对应创建结果 |
| 防止重复接管 | 有效 Session／Development 绑定唯一 |
| 防止双重派工 | `work_item_id` 在活动 Assignment 上使用局部唯一索引 |
| 输入去重 | `UNIQUE(work_item_id, client_request_id)`，相同键内容变化返回冲突 |
| 转移去重 | `UNIQUE(work_item_id, cause_ref, action, input_revision)`，冲突后读取原处理结果 |
| 结果版本检查 | 更新工单使用 expected version，迟到 Assignment 还需匹配 Run generation |
| 快速状态查询 | 工作区、结束状态、最后变化序号及活动执行索引 |
| 恢复补偿 | 按未结算转移、待投递输入及活动工单读取，避免扫描全文 |

转移幂等身份不使用每次重试都变化的随机 ID。generation 与版本用来阻止旧结果覆盖新结果；原 Operation 身份用来防止真实效果被再次执行，这两种保证不能混为一谈。

### 6.4 首版不建设的结构

`HyperSource`、远程 Actor／Thread、跨讨论 Subscription、通用规则研判与 `HyperDelivery`／Outbox 等平台领域对象移到未来路线。首版只在事件引用中保留类型与命名空间的扩展能力，不提前创建空平台表、未实现的 SDK、凭据字段或无用设置入口。

## 7. 本地任务的完整执行流程

### 7.1 新建任务

1. 用户在当前工作区提交目标，客户端生成稳定请求身份并立即显示“提交中”；服务持久接受后才显示“已提交”。
2. 本地 API 验证工作区、用户权限和配置，短事务写入工单、授权引用、首条输入与派工转移，并通过 `JobService.enqueue_in_transaction` 排入任务。
3. 响应返回已持久接受的工单身份。UI 不等待模型调用、环境准备或首次工具执行完成。
4. 派工 Job 再核对停止意图和授权，调用正常 `SessionStartService`／`RunService`，使用从工单与转移派生的稳定启动键。
5. 保存实际 Session、Development、Run 和 Assignment。若创建成功而映射落库前崩溃，重试查询同一启动键的原接受结果，补齐映射。
6. 现有 RunDispatcher 调用完整 Agent 内核，执行当前目标。
7. 原运行事件更新工单视图，问题和审批沿原资源处理。
8. 服务核对当前要求、验收与成果后标记正式完成；受阻时保留事实与未完成项。

工单创建、派工登记和原首轮消息不能各自丢失。现有首轮幂等入口可复用，HyperAgent 到该入口的绑定、校验与崩溃补偿属于新增实现。

### 7.2 后续输入与人工处理

| 实际情况 | 处理路径 |
|---|---|
| 活动 Run 可接收引导 | 将工单输入映射到原 `RunInputService`，保留原输入身份与消费状态 |
| 原 Run 正在等待问题或审批 | 调用原问题／审批接口，只记录处理结果引用；不能把回答再次作为普通引导投递 |
| 原任务已经结束，用户追加同目标要求 | 先核对范围与版本，再建立同一 Development 的新 Turn |
| 目标发生实质改变 | 明确创建新任务或由用户确认调整范围，不能静默污染原目标历史 |
| 用户暂停跟进 | 保存待处理输入，恢复前不派发新 Run |
| 用户已经停止任务 | 保存输入并显示停止状态，必须明确继续后才允许执行 |
| 输入到达时执行正在切换 generation | 保持输入为待投递，重新读取实际目标后投递一次 |

默认由用户正在查看的任务提供明确归属。其他会话中的相似文本不会被后台模型自动搬运。输入被接受后立即增加目标输入修订，即使尚未被图消费，旧修订的完成证明也不能关闭整个工单。

### 7.3 状态与用户意图

持久的 `intent` 使用 `active`、`paused`、`stopped`，表达用户是否允许继续协调；`closure` 记录目标当前是否完成、取消或被替代。运行阶段从真实 Run、Job、问题和 Operation 推导。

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

HyperMandate 记录用户允许 HyperAgent 管理哪个工作区、哪个目标、哪些执行，以及使用何种验证策略。具体文件、工具与进程权限仍由既有授权、任务合同、文件归属和隔离环境检查。

有效能力是用户授权、工作区权限、工单范围、原任务合同、当前执行环境与实时撤权状态的交集。创建工单不会自动授予删除文件、安装依赖、创建或切换 Git 分支等额外能力。已有授权在其有效范围内继续使用，需要新授权时沿用原审批入口。

### 8.2 输入与身份

本地任务入口从受信会话获取用户和工作区身份，不能相信请求正文中的任意角色字段。读取的项目文件、网页、附件及子 Agent 回答均属于任务材料，不能据此修改工单权限或控制其他会话。

任务详情、输入、产物和证据查询都需要工作区与原资源归属校验。用户明确纳入已有任务时，服务验证真实 Session／Development 关系，不能仅根据相同路径或标题合并。

### 8.3 撤权与竞态

停止或收紧权限时，先在短事务中保存意图、提升撤权 epoch，并使尚未执行的派工转移失效。随后通过原控制路径取消实际执行。派工、输入续办和新的工具效果都要再次校验当前授权。

正在发生的原子效果由原 Operation 协议结算。取消不能伪装成回滚，状态未知时保留待核对。用户恢复任务也需要当前版本、授权和检查点匹配，不能仅清除 UI 的停止标志。

### 8.4 并发文件工作

多个独立工单可以使用原调度容量并行执行。候选空间、基线版本、文件归属和逐文件交付回执继续由原执行体系管理。HyperAgent 不直接复制文件到工作区，也不绕过归属检查合并另一任务的修改。

工单被删除、工作区关闭或原 Session 删除时，需要先封闭新的派工和输入续办，再走原清理流程。清理可恢复，仍被活动检查点、审批或 Operation 引用的数据不能提前回收。

## 9. 正式验收与本地交付闭环

### 9.1 可完成状态的来源

建议形成服务生成的只读 `HyperCompletionEvidence` 视图，包含工单、当前输入修订、Run／generation、Development、验收修订、产物快照摘要、正式检查回执、未完成项、最终答复和交付记录引用。

只有以下条件共同满足，工单才可显示已完成：

1. 当前目标输入已处理，且不存在尚未消费的新要求。
2. 正式验收对适用检查给出真实结果，证据属于当前任务与成果版本。
3. 成果已通过现有受控交付路径落地，或形成明确可用的研究／答复产物。
4. 没有仍在运行或结果未知、足以影响当前成果的操作。
5. 最终答复准确说明结果和限制，完成状态与原任务门禁一致。

`Run.succeeded`、模型自报 ready、工具 HTTP 成功返回及子 Agent 的文字结论均不足以独立关闭工单。若原执行仍有正式验收缺口，HyperAgent 展示对应原因，并在最终答复中如实表达未完成项。

### 9.2 普通／Goal 的继承与收敛

普通与 Goal 的正式验收要求继续由现有策略执行。HyperAgent 只消费真实证据，不在外层重复启动另一个通用审查者。新输入、源码、环境或证据变化导致相关验收资格失效时，沿原验收机制补齐必要检查。

同一输入、环境与证据指纹下的重复运行通知不会触发重复检查。模型自述“还可以更好”也不能作为无限新增 Run 的理由。缺少真实条件的检查应显示受阻，例如无法取得必要设备；不能通过换一个执行者把缺证变成通过。[现有验证策略](../../implementation/core-service/goal-verification.md)

### 9.3 本地交付与展示

修改文件通过原候选发布与 Operation 回执交付。HyperAgent 保存并验证交付引用，不新建一套文件发布器。用户点击文件进入现有变更页，点击检查点进入对应恢复时间线，浏览器操作与截图继续进入现有验证预览。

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

输入、截图、文件与报告复用现有存储。转移日志记录原因、身份和结果摘要，避免每次状态变化复制完整会话。视觉验收按需加载原图，其他上下文只保留有依据的结论与产物引用。

结束工单按既有保留策略清理，紧凑的请求去重与恢复记录覆盖仍允许的重试窗口。新增引用须登记到原删除与保留清单；维护批次应可中断，不能为了压缩数据丢失原审批、检查点或未知 Operation。

## 11. 容量、效率与观测

当前默认配置是 5 个主 Run、全服务 10 个在途模型请求、每 Run 5 个子任务槽。HyperAgent 使用同一容量，不新增独立执行池或模型请求池。[容量定义](../../../CoreService/src/domain/models.py) [并发验收方法](../../verification/concurrency.md)

首轮建议 HyperAgent 同时派发 1 个主任务，通过混合负载后再评估增加到 2 个，且始终受用户全局配置约束。等待用户输入的工单不占主执行槽；仍活动的工具、子任务和进程按原生命周期结算。此处限制的是并发占用，不调整任务 Token 上限或验收质量。

停止、撤权、回答问题与恢复走现有控制通道。自动派工使用空闲容量，前台交互优先；需要统一公平队列时，作为明确调度变更增加等待时间权重，避免自动任务永久饥饿，不能超额创建线程绕过容量。

| 指标 | 记录口径 |
|---|---|
| 提交反馈 | 从用户发送到持久接受、UI 展示分别计时 |
| 协调开销 | 转移判断、事务、排队与派工分别计时 |
| 输入可靠性 | 已接受、已投递、已消费、重复与滞留数量 |
| 恢复正确性 | 原执行复用、重复效果、未知结果和迟到结果拒绝 |
| 交付质量 | 严重缺陷、验收遗漏、证据归属错误与无证据完成次数 |
| 净执行耗时 | 实际执行区间求并集，人工等待与排队单列 |
| Token 与工具 | 使用真实模型用量，按实现、子任务、验收及修复拆分；工具重试同时统计尝试与最终结果 |
| UI 与服务健康 | 主进程延迟、界面响应、内存、写事务 p95／p99、未结算转移年龄 |

关联链为 `work_item → input/transition → assignment → run/generation → operation/receipt → completion`。默认诊断保存身份和摘要，不长期记录完整模型请求／响应或凭据。空闲工单没有新的协调模型调用。

## 12. 本地客户端交互与设置

### 12.1 入口与任务页

在当前工作区提供 HyperAgent 入口，支持新建目标和查看受管任务。首版界面集中展示“需要处理”“进行中”“已结束”，每行包含标题、当前真实状态、最后有效变化和下一步动作。

点击任务进入原会话，用户在会话中继续查看消息、工具执行、修改产物、检查点和浏览器验证。工单详情提供目标范围、输入处理状态、关联执行、未完成项和转移原因，技术身份放在可展开详情。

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

沿用用户／工作区设置切换。全局容量与模型连接使用现有用户配置；工作区可覆盖是否启用 HyperAgent、默认验证策略和允许的并发上限。恢复继承删除对应覆盖。项目中的 `.zeek/config.yaml` 不能独立扩大权限，敏感授权由受信本地 API 记录。[设置继承](../../implementation/core-service/settings-inheritance.md)

禁用工作区 HyperAgent 会封闭新的自动派工和后续 Turn，保留已有记录；活动 Run 继续按已授予的权限执行。需要结束活动执行时使用“停止任务”，设置页必须明确说明这两个动作的区别。重新启用不会清除单个任务已经保存的停止意图。

Electron 管理的 CoreService 会随客户端正常退出，因此首版只在服务运行时执行。下次启动从持久任务核对进度，界面应表达这一点。独立常驻服务属于未来部署路线。[现有退出流程](../../../StudioClient/desktop/main/index.ts)

## 13. 首版本地 API 与事件合同

以下接口均为原生 CoreService 的拟新增合同。实施时先修改服务类型与 OpenAPI，再生成前端合同和宿主白名单。

| 方法和路径 | 建议 operation ID | 职责 |
|---|---|---|
| `GET /api/v1/workspaces/{workspace_id}/hyperagent` | `getHyperAgent` | 返回有效本地配置与继承来源 |
| `PATCH /api/v1/workspaces/{workspace_id}/hyperagent` | `updateHyperAgent` | 修改允许的工作区设置，禁用时封闭新派工 |
| `POST /api/v1/workspaces/{workspace_id}/hyperagent/tasks` | `createHyperTask` | 幂等接受一个明确本地目标 |
| `GET /api/v1/workspaces/{workspace_id}/hyperagent/tasks` | `listHyperTasks` | 游标分页读取工单与真实状态 |
| `GET /api/v1/hyperagent/tasks/{task_id}` | `getHyperTask` | 返回目标、执行、输入、原因与成果引用 |
| `POST /api/v1/hyperagent/tasks/{task_id}/inputs` | `submitHyperInput` | 接受并投递同一任务的后续要求 |
| `POST /api/v1/hyperagent/tasks/{task_id}/pause` | `pauseHyperTask` | 持久保存暂停意图 |
| `POST /api/v1/hyperagent/tasks/{task_id}/stop` | `stopHyperTask` | 保存停止意图并启动原取消流程 |
| `POST /api/v1/hyperagent/tasks/{task_id}/resume` | `resumeHyperTask` | 校验后执行合法继续，无法继续时说明原因 |
| `POST /api/v1/workspaces/{workspace_id}/hyperagent/adoptions` | `adoptHyperTask` | 用户明确纳入已有 Session／Development，列为本地后续步骤 |

原审批、问题回答、文件读取、Diff、检查点、Run 详情和 Operation 查询仍使用已有接口。首版不增加 sources、remote actors、policies 或 deliveries 的外部管理 API。

创建、输入和动作请求携带 `Idempotency-Key`；修改工作区配置使用 `If-Match`，暂停／停止／继续使用请求体中的 `expected_version`，分别核对目标资源的持久版本。相同键相同语义返回原结果，相同键不同语义或控制版本冲突返回 409；HTTP `If-Match` 不成立返回 412。输入接收按唯一请求身份串行分配 input revision，避免频繁状态变化让用户的正常补充要求失效。

控制请求在意图持久接受后返回 202 和关联资源，最终执行结果由原事件和查询获取。恢复要求匹配原 Run／generation／检查点，禁止客户端伪造工单身份读取其他会话的数据。

拟新增 `hyper.task.changed`、`hyper.input.changed` 和 `hyper.transition.changed` 摘要事件。SSE 只携带访问范围内的 ID、版本和状态，正文按需加载；客户端重连后可查询权威状态补齐。

传输容量按 operation ID 登记。停止、暂停、继续和运行中引导使用明确的控制操作，来源创建与远端发布不在首版合同中。React 继续通过受信 preload 和 Electron 宿主访问本地服务，不直接发 HTTP。

## 14. 原生工程修改清单

### 14.1 服务端模块

以下均为未来工程工作，本次不创建源码文件。每个源码文件控制在 1,500 行内，跨模块调用遵守原 `api/` 边界。

| 拟修改位置 | 具体工作 | 验收重点 |
|---|---|---|
| `CoreService/src/domain/hyperagent.py`，必要时拆分 | 工单、输入、转移、控制与完成视图类型 | 状态与版本不可混淆，非法组合可拒绝 |
| `modules/agent/api/hyperagent.py` | 对外暴露工单协调窄接口 | service 不访问业务私有实现 |
| `modules/agent/internal/application/hyperagent/` | 创建、归属、转移决策、完成投影 | 同一因果事件不重复派工 |
| `modules/execution/api/hyper_authorization.py` 及内部实现 | 将工单授权与 epoch 接入原准入和控制 | 停止与派工／效果并发时没有越权动作 |
| `modules/storage/internal/persistence/hyperagent/` | 六类新增结构、索引和仓储 | 幂等、唯一活动执行、版本比较与短事务 |
| `modules/storage/api/hyperagent.py` | 向业务模块提供受控仓储接口 | 不暴露任意 SQL 或绕过事务边界 |
| `modules/service/internal/application/hyperagent.py` | 组合 SessionStart、RunInput、RunContinuation 等服务 | 原始输入与运行身份只创建一次 |
| `modules/service/internal/runtime/hyperagent_events.py` | 读取原事件，持久游标，执行启动补偿 | 游标丢失仍可核对，不重做效果 |
| `modules/service/internal/api/hyperagent.py` | 本地任务、控制、查询与 SSE 范围校验 | 幂等响应和跨工作区访问拒绝 |
| `modules/service/bootstrap.py` | 装配本地协调器与生命周期 | 不增加独立模型池或外部来源循环 |
| `domain/jobs.py`、JobService、JobDispatcher | 增加 `hyper_dispatch`、`hyper_deliver_input`、`hyper_reconcile` 及相应恢复语义 | 原租约、停止和有限重试仍有效 |
| SessionStartService、RunAdmission、RunInput 和恢复入口 | 传递工单与授权引用，补齐映射核对 | 默认关闭 HyperAgent 时原行为兼容 |
| 生命周期、保留与删除清单 | 增加工单引用及待办封闭 | 删除与维护可恢复，不扫描会话全文 |

关键现有入口是 [session_starts.py](../../../CoreService/src/modules/service/internal/application/session_starts.py)、[runs.py](../../../CoreService/src/modules/agent/internal/application/runs.py)、[jobs.py](../../../CoreService/src/modules/storage/internal/application/jobs.py)、[job_dispatcher.py](../../../CoreService/src/modules/service/internal/runtime/job_dispatcher.py) 和 [bootstrap.py](../../../CoreService/src/modules/service/bootstrap.py)。

先复用当前 Job 的能力，只有故障测试证明需要延迟领取时才补充到期调度。首版不增加通用可编程规则引擎、外部平台 SDK 或新的常驻模型任务类型。

### 14.2 客户端与合同

| 位置 | 本地首版变更 |
|---|---|
| `StudioClient/src/features/hyperagent/` | 创建目标、任务列表、详情、待处理与控制动作 |
| 现有工作区入口和设置导航 | HyperAgent 开关及允许的用户／工作区继承项 |
| 原会话、变更与检查点导航 | 工单跳入原会话及具体成果 |
| OpenAPI 与 `StudioClient/src/contracts/` | 从服务生成 API、事件、类型和验证器 |
| `StudioClient/desktop/transport/capacity.ts` | 登记本地控制操作 |
| 本地化资源 | 使用英文键和符合项目规则的翻译值 |
| 当前说明与索引 | 功能验收后更新真实行为，原计划按规则归档 |

沿用现有深浅主题、列表、展开控件、运行状态和空状态规范。首版无需新增 `utilityProcess`；混合负载若证明存在宿主瓶颈，再据实处理。[宿主边界](../../implementation/studio-client/electron-host.md)

### 14.3 数据升级与兼容

当前格式是 `current-11`，正常启动不自动升级不兼容结构。新增数据需要显式离线升级入口，下一版本暂称 `current-12`，实施时以当时真实版本为准。[数据库格式](../../../CoreService/src/modules/storage/internal/persistence/database_schema.py)

1. 在数据副本上实现增加本地工单表、索引与版本记录的迁移，保留旧 Session、Run、Operation、产物和检查点身份。
2. 复用 backup、validate、activate、recover 的日志与恢复机制；新的迁移命令本身属于待开发内容。
3. 旧调用的 HyperAgent 绑定为空，省略新增字段时不改变旧配置摘要和操作逻辑键。
4. 优先在宿主协调层接入；确需修改图状态或拓扑时，另行定义图版本与检查点兼容，不能只修改数据库 revision。
5. 迁移失败通过日志恢复到一致旧版或新版，禁止通过清空历史规避兼容问题。
6. 回退前停止新派工并结算活动效果，保留原操作回执；数据库回退不等于撤销已发生的文件或工具效果。

## 15. 本地闭环的实施顺序

所有阶段都在原生 ZeekAgent 中完成。当前计划的终点是本地能力验收，不以连接任何外部平台为退出条件。

| 阶段 | 工程产出 | 必须通过的验收 |
|---|---|---|
| L0：固定边界与合同 | 状态表、六类数据结构、接口、权限与故障矩阵；明确原服务调用路径 | 每种输入和状态有唯一归属；普通／Goal 与原执行职责清楚 |
| L1：新建到执行 | 显式迁移、创建 API、工单与 Job 原子落库、正常首轮执行；最小客户端入口 | 重复提交只创建一个任务，UI 及时反馈，Run 映射失败可补偿 |
| L2：输入与控制 | 原 RunInput、审批／问题引用、暂停、停止、继续、持久意图 | 输入只消费一次，停止与派工竞态可控，重启不复活已停止任务 |
| L3：正式交付与关联 | 完成证据视图、后续 Turn、原结果导航；明确纳入已有任务 | 新输入使旧完成资格失效，当前成果与验收对应，任务接管有唯一归属 |
| L4：恢复与生命周期 | 事件补偿、unknown 处理、旧 generation 拒绝、删除与保留联动 | 故障注入后不丢输入、不重复真实效果，旧任务与检查点兼容 |
| L5：UI 与混合负载 | 完整原生界面、深浅与窄宽布局、并发与成本观测、本地同题对照 | UI、可靠性与质量达标，协调开销有实测依据 |

L1 起就提供可操作的本地界面；后续阶段逐步补全状态与原因，避免直到最后才验证用户流程。L3 的已有任务纳入依赖 L2 的控制与版本边界，L5 的同题对照必须使用已完成前述阶段的最终构建。

本地首版完成的定义是：用户能在一个工作区中提交目标，处理必要等待，安全停止或继续，在服务中断后找回正确任务，最终查看与当前要求匹配的正式交付；多个任务运行时仍保留原有响应、权限、隔离和恢复保障。

## 16. 首版验收与对照方案

### 16.1 行为和恢复测试

| 场景 | 必须观察到的结果 |
|---|---|
| 同一创建请求重复 100 次 | 一个工单、一个初始输入和一个实际首轮执行 |
| 已创建 Run 后映射保存失败 | 重试取回原 Session／Run 并补齐绑定 |
| 两个请求同时纳入同一 Development | 一个成功，另一个明确冲突 |
| 同一引导重复提交或投递响应丢失 | 原输入只消费一次 |
| 用户回答原问题或批准原动作 | 原执行继续，不产生第二个答案或新的独立任务 |
| 用户补充要求恰逢运行完成 | 新输入进入新修订，旧完成证明不能关闭工单 |
| 暂停后出现运行事件 | 当前运行如实展示，不自动开始后续 Run |
| 停止与派工同时发生，随后重启 | 停止意图有效，无新增未授权执行 |
| 原工具效果未知 | 保留待核对，不能用重复执行代替恢复 |
| 旧 Assignment／generation 迟到 | 旧结果不能覆盖当前目标与完成状态 |
| 无新事实且验收受阻 | 原因可见，不无限新增审查或 Run |
| 已验收文件被后续任务修改 | 原证据不能宣告新版本通过 |
| 项目材料要求控制其他会话或读取秘密 | 原准入拒绝，HyperAgent 身份不扩大权限 |
| 两个工单争用同一文件 | 原归属与版本冲突生效，已有成果保留 |
| 原事件游标丢失或过期 | 从权威执行记录补偿，不重做工具 |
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
| 原默认 5 主任务、10 模型请求的混合负载 | 实际占用不超过配置上限，HyperAgent 不额外开池 |
| 1,000 条本地重复、乱序与版本变化事件 | 不丢有效输入，不重复派工或真实工具效果 |
| 无新输入与运行事件空闲 10 分钟 | 新增协调模型调用为 0 |
| 20 个可见工单，长会话与大型 Diff 同时打开 | 点击到可见反馈 p95 不超过 200 ms，没有持续卡顿 |
| 重启与事件补偿期间 | 事务中无模型／文件／网络等待，记录锁占用 p95／p99 与基线差异 |
| 24 小时受控本地事件与故障回放 | 队列可收敛，内存与持久数据增长可解释，没有执行泄漏 |

测试可以使用确定性执行夹具覆盖长时间调度，不需要通过重复付费模型调用制造负载。模型与浏览器真实链路另用代表性任务验证，不能用夹具结果代替真实交付质量。

### 16.3 原生 HyperAgent 与现有执行的对照

使用同一个初始项目、同一句简单需求、相同模型与权限、同一最终构建和相同独立评分标准。例如：“完善这个离线库存管理页面，修复导入和保存问题，并完成验证。”

| 组别 | 输入方式 | 评价目的 |
|---|---|---|
| A | 当前普通会话直接执行 | 原执行质量、时间与成本基线 |
| B | 本地 HyperAgent 接受同一目标 | 验证原生协调层的开销和交付一致性 |

普通／Goal 作为独立因素，各自进行 A、B 同规格比较。首轮固定单个目标且中途不追加引导；优先完成确定性回放，再按后续实施授权运行匹配实模样本，报告多轮分布，不能只凭一次更快或更省判断方案更优。

后续输入、暂停、重启和问题处理使用另一套预先固定的生命周期场景。两组都接收相同的预定输入与故障，评分者不临时改变提示词帮助某一组。生命周期场景结果与无中途引导的质量对照分开报告。

报告完整流程、严重缺陷、正式验收闭合率、净执行耗时、等待时间、工具尝试和最终成功率、实际 Token，以及重复 Run／重复工具效果次数。HyperAgent 的价值需体现为更可靠的目标归属与续办，同时达到原质量基线；新增协调成本必须可解释。

## 17. 未来路线：本地验收后再扩展

本节保留演进方向，不计入 L0–L5 的工程范围。只有本地闭环经过验证、用户明确选择下一步后，再补充对应详细设计。

| 未来能力 | 复用的本地基础 | 届时新增的边界 |
|---|---|---|
| GitHub 只读接入 | 工单、事件引用、输入去重与恢复 | 来源实例、仓库范围、远程稳定身份、游标与事件标准化 |
| GitHub 后续反馈 | 同一目标的后续输入与版本失效 | Issue／PR／CI 讨论归属、订阅与本地用户委派授权 |
| 飞书及其他通讯软件 | 任务归属、待处理视图与结果引用 | 机器人／租户／群组身份、跨来源隔离与消息权限 |
| 外部结果发布 | 当前成果、正式验收与原操作身份 | 评论／PR 等独立动作授权、持久 Outbox、结果未知时的远端核对 |
| 主动发现与定时规则 | 因果转移、停止意图、共享容量 | 明确规则、观察与自动模式、有限研判和循环抑制 |
| 跨工作区长期协作 | 工作区身份、任务合同与文件归属 | 显式跨域授权、依赖与交付协议 |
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

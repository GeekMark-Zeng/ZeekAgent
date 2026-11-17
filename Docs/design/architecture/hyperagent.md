---
status: planned
reviewed: 2026-11-17
---

# HyperAgent 设计与实施方案

本文为 ZeekAgent 的 Super Agent 设计提案。目标是让 ZeekAgent 在用户明确授权的范围内持续接收任务、跟进反馈、调用现有 Agent 执行工作，并在需要决策或成果可用时通知用户。

本文基于源码和文档核读，定义待实现的架构、接口、状态、实施步骤与验收标准。HyperAgent 尚未实现，文中的新增能力、参数与接口均为提案，性能指标是待验证目标。本次研究产出为文档。

## 1. 结论与版本依据

**ZeekAgent 适合引入 HyperAgent。推荐在 Python CoreService 中增加事件接入和长期任务协调能力，任务执行继续调用已有的 `create_zeek_agent` 内核。** DeepSeek 原型提供了值得借鉴的业务模型，ZeekAgent 已有的准入、隔离、任务归属、质量门禁和恢复机制可以承担执行底座。

HyperAgent 的价值在于连接多个时间点的工作。例如用户在 Issue 中提出需求，Agent 实现并验证，随后接收同一 PR 的评审意见和 CI 结果，继续原任务，最终交付。它还可以根据用户预先配置的规则发现待办，例如某个受管仓库的特定 CI 持续失败。自主接单的权限来自这些明确配置的规则。

| 核读对象 | 固定版本 | 用途 |
|---|---|---|
| DeepSeek 原型 | `8c32a9dc5d72c033816c6a8110b37f40cf94fba4`，提交时间为 2026-10-31 UTC | 分析公开原型实际实现 |
| ZeekAgent | `de9654d1f942280e343284615c9731414d5995ad` | 确定可复用模块和实施起点 |
| ZeekAgent 数据库 | `current-11` | 制定增量数据升级方案 |

上游 README 将该项目定位为研究原型，并说明公开版本与内部实现、设计文章存在差异。本文以固定提交中的实现为依据，涉及未来演进的建议单独写入 HyperAgent 方案。[上游 README][D1]

## 2. DeepSeek Super Agent 的作用和原理

### 2.1 它处理的工作

原型面向一个 GitHub 仓库，通过 GitHub 和可选的飞书来源获取事件。收到请求后，主 Session 判断如何处理，执行 Session 在自己的目录中工作，结果回到原讨论。管理面板集中展示等待人工处理的任务和系统问题。调用模型、工具、Session、子 Agent 等基础能力由 DeepSeek Harness 提供。[项目说明][D1] [依赖与宿主声明][D2]

```mermaid
flowchart LR
  Source[GitHub 或飞书来源] --> Trigger[持久化事件]
  Trigger --> Gate[身份与策略准入]
  Gate --> Eval[主 Session 研判与路由]
  Eval --> Ticket[带授权范围的工单]
  Ticket --> Assignment[派工与执行 Session]
  Assignment --> Report[报告或人工问题]
  Report --> Outbox[持久投递队列]
  Outbox --> Channel[原讨论渠道]
  Trigger --> Subscription[讨论订阅]
  Subscription --> Assignment
```

### 2.2 关键机制

| 机制 | 原型中的具体做法 | 对 ZeekAgent 的意义 |
|---|---|---|
| 持续接入 | Source 将平台事件转换为 Trigger，保存读取位置，识别自己的消息 | 从一次请求扩展为长期跟进，减少漏消息和自触发 |
| 准入与研判 | Gate 核对发送者和规则，模型负责 accept、attach、ignore 等判断 | 用确定性约束限制模型决策的执行范围 |
| 工单与授权 | Ticket 引用 Mandate，后者记录来源、范围和策略版本 | 工作的理由、权限和生命周期可追踪 |
| 订阅与归属 | 讨论可为已有工单提供后续输入，也可只提供上下文 | 让同一问题回到原执行者，避免每条回复都创建新任务 |
| 分离协调与执行 | 主 Session 路由，Executor Session 实现和验证 | 协调上下文可保持较小，任务之间可独立推进 |
| 持久副作用 | 在状态事务内记录待执行工作，提交后执行网络或 Session 操作 | 服务重启后可核对和继续未完成工作 |
| 人工介入 | 通过结构化 Report 和问题表示需要谁做什么 | UI 可以显示具体阻塞原因与操作入口 |

上述概念与关系由原型的领域模型和 `Engine` 实现。`Engine` 的事务方法按调用角色暴露窄接口，运行时把外部请求和模型工具调用转换为这些命令。[领域模型][D3] [Engine 源码][D4]

### 2.3 为什么它能够持续运行

原型使用 SQLite 保存事件、讨论、决策、工单、派工和待执行副作用。后台循环处理到期工作，失败采用退避，Session 收到新事件后再唤醒。准备目录、执行工具和网络请求在事务之外完成。回复同时记录回执和投递任务，GitHub 评论附带稳定标记，重试前查询该标记。[持久存储][D5] [Effects 队列][D6] [Outbox][D7] [GitHub 回复][D8]

执行状态与业务完成分开。工作可以等待人工回答、等待评审或等待新事件。存在 PR 时，提交 ready 报告后仍可能继续等待外部结果；后台命令与子 Agent 也影响执行槽位的占用。原型对忙碌时中断的执行创建新 Assignment，并提供恢复说明。[执行流程][D9] [Assignment 源码][D10]

### 2.4 需要适配的实际边界

| 原型实现或边界 | HyperAgent 的处理建议 |
|---|---|
| 依赖 DSH、Cordis、DSH Session 与 Web UI 插件 | 采用其领域思路，使用 ZeekAgent 的 Python 服务和 Electron UI |
| 执行目录和命令包装主要建立默认工作环境，上游明确说明它们不构成安全边界 | 每次效果调用继续经过 ZeekAgent 的路径、权限、隔离和归属检查 |
| 自动合并条件主要写在交付提示词中，宿主没有专用合并判定 | 发布、推送、PR 创建和合并作为独立能力授权，发送前由服务验证 |
| ready 来源于 Executor 的状态报告 | HyperAgent 对“可交付”状态核对现有正式验收、快照和交付授权 |
| 中断恢复会提示模型检查已发生的外部操作 | 外部操作同时使用持久操作身份、查重和 unknown 状态核对 |
| 主动规则变更通知活动工单，恢复时重新验证授权 | ZeekAgent 在后续工具与发布边界实时检查权限收紧，并保存安全停止进度 |

这些适配针对本项目已有的执行保证。原型的工作目录、无审批 Shell 和合并提示词边界见上游执行说明，报告到工单状态的转换可在源码中核对。[执行与恢复][D9] [报告处理][D10] [策略与授权][D11]

提示词和 Skill 在原型中负责角色说明、沟通习惯和知识。它们支持版本化与人工覆盖，宿主继续执行参数和权限检查。本文不据此推断模型权重会自我训练、模型能力会自行提升，或重复检查能够保证更高质量。HyperAgent 的效果需通过后文的实际任务和故障回放验证。[提示词机制][D12]

### 2.5 接入方式选择

| 方案 | 收益 | 代价与适用范围 | 建议 |
|---|---|---|---|
| 整体嵌入 DSH 插件 | 能使用原型现成控制台 | 增加 DSH Session、权限、持久化和生命周期，与现有底座重叠 | 适合独立技术试验 |
| 独立 DSH 服务调用 ZeekAgent | 可先验证外部事件接入 | 跨服务状态、取消和恢复需要额外对齐，还需维护两套运行时 | 作为外部集成路线保留 |
| 原生 HyperAgent | 复用现有执行、安全、数据和桌面入口 | 需要实现事件领域、来源适配器和授权投递 | **推荐产品路线** |

原型采用 MIT 许可。后续若复用实质性代码或文本，应保留相关版权和许可说明，新增依赖另做许可核对。本方案优先复用 ZeekAgent 自身模块。[上游许可][D13]

## 3. ZeekAgent 的现有基础与缺口

### 3.1 已核对的复用位置

| 当前能力 | 实际入口 | HyperAgent 的用法 |
|---|---|---|
| 完整 Agent 图 | [zeek_agent.py](../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py) | 执行实现、协调、验收、修复和答复 |
| 创建会话及首轮任务 | [session_starts.py](../../../CoreService/src/modules/service/internal/application/session_starts.py) | 首次接单创建正常会话，沿用首轮消息幂等性 |
| Run 准入 | [RunService 与 RunAdmission](../../../CoreService/src/modules/agent/internal/application/runs.py) | 绑定 HyperAgent 授权，在事务内核对是否仍允许派工 |
| 持久运行调度 | [RunDispatcher](../../../CoreService/src/modules/service/internal/runtime/dispatcher.py) | 使用现有主任务执行槽、取消和恢复路径 |
| 后台 Job | [JobService](../../../CoreService/src/modules/storage/internal/application/jobs.py)、[JobDispatcher](../../../CoreService/src/modules/service/internal/runtime/job_dispatcher.py) | 接单与待办原子入库，网络和模型调用在提交后执行 |
| 运行中引导 | [RunInputService](../../../CoreService/src/modules/execution/internal/application/run_inputs.py) | 在安全边界吸收已有工单的新要求 |
| 检查点继续 | [RunContinuationService](../../../CoreService/src/modules/agent/internal/application/run_continuations.py) | 核对原 Run、generation、检查点和未知效果后继续 |
| 动态子任务 | [TaskExecutor](../../../CoreService/src/modules/agent/internal/runtime/task_executor.py) | 由执行 Agent 根据任务需要委派，使用原任务合同和租约 |
| 任务关系与历史 | [development_routing.py](../../../CoreService/src/modules/agent/internal/application/development_routing.py) | 在已授权范围内复用目标与历史，减少重复理解 |
| 质量与交付 | [VerificationStage](../../../CoreService/src/modules/agent/internal/runtime/verification_stage.py)、[交付门禁](../../../CoreService/src/modules/agent/internal/runtime/delivery_stage.py) | 从服务核验的证据导出交付状态 |
| 工作区隔离 | [工作区与工具实现](../../implementation/core-service/workspace-and-tools.md) | 每项工作独立候选环境，按受控集成路径交付 |
| 桌面网络与状态 | [Electron 宿主](../../implementation/studio-client/electron-host.md)、[传输容量](../../../StudioClient/desktop/transport/capacity.ts) | 继续使用 preload、受信宿主、HTTP 和 SSE |

目前已有 GitHub Gist 发布适配和 `github_token` 凭据类型，可作为凭据管理与受限 HTTP 的实现参考。研究范围内未发现完整的 GitHub／飞书事件接单、跨讨论工单订阅或 HyperAgent 模块，因此这些应列为新增能力。[现有 Gist 适配](../../../CoreService/src/modules/capabilities/web/internal/integrations/gists.py)

### 3.2 与 Goal 的关系

当前源码的 `TurnCreate.verification_strategy` 和 `VerificationPolicy` 仍包含 `standard`、`goal`，客户端也有 `GoalControl`。早期架构文章中的“没有模式”表述应结合这些实际接口理解，不能据此移除当前验收策略。本方案采用源码和较新的任务验证策略说明作为依据。[Run 输入](../../../CoreService/src/domain/runs.py) [验证策略类型](../../../CoreService/src/domain/verification_policy.py) [Goal 当前实现](../../implementation/core-service/goal-verification.md)

| 维度 | 负责决定 | 建议行为 |
|---|---|---|
| HyperAgent | 从哪里接任务、何时跟进、把消息交给谁、向哪里交付 | 工作区级长期协调 |
| 普通／Goal | 单个任务的验收投入和收敛规则 | 使用既有策略，按任务冻结并审计后续调整 |
| 权限和隔离 | 允许读写什么、能调用哪些工具、是否允许发布 | 每次执行边界由服务检查 |

HyperAgent 接单时继承工作区的验证策略。用户或已批准规则可以明确选择 Goal。推断接单本身不降低验收要求，也不把每次事件都变成新的独立审查。默认不额外设定输出 Token 上限或任务总时长预算。

## 4. 产品形态与首版范围

### 4.1 工作区中的使用过程

1. 用户在工作区设置中启用 HyperAgent，选择工作区、来源及模型绑定。
2. 连接来源时说明读取范围、哪些身份能够派任务、哪些行为允许自动执行，以及结果可以发布到哪里。首版也可只使用客户端内的任务入口。
3. 对主动发现的候选，默认记录“如果启用自动接单会如何处理”，用户可以查看理由并手动接单。
4. 接受任务后，在原有会话列表生成正常会话，HyperAgent 列表显示任务标题、来源和状态。用户点击即可进入该会话。
5. 执行中的浏览器操作、截图、变更和检查点沿用现有面板。
6. 后续消息优先回到已有任务。跨范围需求形成新的候选，用户可以查看关联理由。
7. 需要决策时，在 HyperAgent 的待处理列表显示具体问题、已有进展及可操作按钮。
8. 任务交付后继续观察被明确订阅的讨论，用户可暂停跟进或停止该任务。

建议首版提供侧栏 HyperAgent 入口和工作区设置页。会话输入区可增加 `/hyperagent` 打开当前工作区的控制页；启用、停用及授权通过清晰的设置动作完成。Goal 标识继续表达验收策略。

### 4.2 分阶段交付范围

| 阶段产品 | 包含能力 | 退出条件 |
|---|---|---|
| 本地闭环 | 本地请求、事件回放、授权接单、运行绑定、待处理状态、暂停停止恢复 | 能完成一项任务并正确吸收后续消息 |
| GitHub 接入 | 单来源绑定一个受管仓库，接收 Issue／PR 评论和 CI，记录关联与读取位置 | 断网重连与重复事件不制造重复任务 |
| 受控交付 | 生成结果草稿，按已授权动作发布评论、分支或 PR | 部分成功、超时和撤权均可核对 |
| 主动规则 | 根据用户保存的规则处理推断事件，先观察后启用自动接单 | 观察结果达到接单准确性要求 |
| 飞书接入 | 群／话题／私聊范围、机器人身份、按来源准入、消息回投 | 通过身份与跨渠道泄露测试 |
| 常驻运行 | 显式运行独立 CoreService，连接桌面或其他已授权界面 | 经过服务生命周期和长期负载验收 |

当前 Electron 管理的 CoreService 会随客户端正常退出。首版应明确显示“服务运行时跟进”，下次启动通过来源游标补采。常驻能力使用独立服务部署路线，属于后续显式配置的产品能力。[现有退出流程](../../../StudioClient/desktop/main/index.ts) [独立服务指南](../../guides/core-service.md)

## 5. 总体架构

```mermaid
flowchart TB
  Local[本地任务入口] --> Intake[事件接入服务]
  Remote[GitHub / 飞书] --> Adapter[来源适配器]
  Adapter --> Intake
  Intake --> Journal[持久事件与消息归属]
  Journal --> Gate[身份和规则准入]
  Gate --> Routing[确定性路由或受限模型研判]
  Routing --> Coordinator[HyperAgent 协调服务]
  Coordinator --> State[任务 / 授权 / 待办事务]
  State --> Jobs[现有 JobDispatcher]
  Jobs --> Admission[SessionStartService / RunService]
  Admission --> Runs[现有 RunDispatcher]
  Runs --> Kernel[create_zeek_agent]
  Kernel --> Workers[原有有界子任务与工具]
  Workers --> Evidence[快照 / 操作回执 / 质量门禁]
  Evidence --> Coordinator
  Coordinator --> Outbox[受控发布记录]
  Outbox --> Channel[渠道写入适配器]
  Channel --> Remote
  State --> Events[现有事件日志和 SSE]
  Events --> Host[Electron 受信宿主]
  Host --> UI[HyperAgent 页面与原会话面板]
```

### 5.1 模块归属

遵守现有模块依赖方向，在既有服务中实现。`service` 负责来源生命周期、公开 API 和组合装配，`agent` 负责接单与工单协调，`execution` 负责授权和实际效果准入，`storage` 负责事务与索引。外部平台协议放在 `capabilities/web`，通过窄协议接收参数、返回数据。来源适配器不直接修改任务表。[模块边界](../../../CoreService/module-boundaries.toml)

### 5.2 协调模型的职责

协调模型只需读取当前事件、相关工单概要和规则，返回候选动作、目标工单、依据、范围与需要人工处理的原因。明确引用现有工单、纯 CI 状态更新、重复事件和控制动作优先走确定性处理。只有语义判断确有必要时调用模型。

主实现、调查、编码和验收由任务自己的完整 Agent 执行。HyperAgent 不为每条消息重复规划技术方案，也不先完整分析再把同样工作交给执行者。路由摘要始终附带原始消息引用，执行者能读取授权范围内的原文。

模型研判作为持久的有限 Job 执行，复用现有模型路由与请求容量。模型调用期间释放数据库事务。研判结果提交时再次核对事件版本、策略版本及任务版本，过期结果作废后重新排队。

## 6. 领域模型、身份与数据

下列名称为拟新增类型。数据库字段采用英文，面向用户的页面使用任务、来源、授权范围、待处理等名称。

### 6.1 持久对象

| 对象 | 核心字段 | 不变量 |
|---|---|---|
| `HyperSource` | `id`, `workspace_id`, `kind`, `scope`, `credential_ref`, `enabled`, `cursor`, `version`, `health` | 来源绑定明确工作区与平台范围，游标只在事件持久化后推进 |
| `HyperEvent` | `id`, `source_id`, `native_id`, `native_revision`, `thread_key`, `actor_ref`, `actor_kind`, `received_at`, `occurred_at`, `body_ref`, `digest` | 原文不可变，编辑形成新版本，外部时间不承担数据库排序职责 |
| `HyperThread` | `source_id`, `native_thread_id`, `version`, `eval_lease`, `eval_cursor` | 同一讨论同时最多一个有效研判，版本变化能使旧判断失效 |
| `HyperDecision` | `event_ids`, `policy_revision`, `action`, `work_item_id`, `reason`, `matched_rule_ids`, `evidence_refs`, `model_binding_ref` | 接受一组事件前必须有可核对的准入依据 |
| `HyperWorkItem` | `id`, `workspace_id`, `title`, `origin_event_id`, `mandate_id`, `session_id`, `development_id`, `state`, `followup_state`, `version`, `stop_reason`, `completion_ref` | 独立业务任务，执行身份由正常 Session／Development／Run 提供；暂停和停止意图持久保存 |
| `HyperMandate` | `id`, `requester_ref`, `issuer_ref`, `scope`, `actions`, `destinations`, `policy_revision`, `revocation_epoch` | 批准范围被冻结，撤销状态由服务维护，模型不能扩大它 |
| `HyperAssignment` | `id`, `work_item_id`, `run_id`, `generation`, `input_revision`, `mandate_revision`, `status` | 一个工单同时只有一个活动 Assignment，迟到回执不能覆盖替代执行 |
| `HyperSubscription` | `work_item_id`, `thread_key`, `purpose`, `active`, `version` | `followup` 和 `context` 分开，订阅本身不授予新增动作 |
| `HyperEventOwner` | `source_id`, `native_id`, `work_item_id`, `decision_id`, `version` | 同一来源请求有一个主要执行所有者，编辑和重放不会产生第二个所有者 |
| `HyperInput` | `event_id`, `work_item_id`, `assignment_id`, `run_input_id`, `delivery_state`, `consumed_at`, `disposition` | 区分等待投递、已投递、已消费和已处理，重放复用原输入身份 |
| `HyperPolicyRevision` | `id`, `workspace_id`, `rules`, `principals`, `proactive_mode`, `base_revision`, `created_by` | 保存不可变修订，更新要求匹配原版本 |
| `HyperDelivery` | `id`, `work_item_id`, `purpose`, `destination`, `body_ref`, `artifact_refs`, `head_digest`, `operation_id`, `status`, `remote_id`, `version` | 发布内容、目标和验收版本在入队时确定，发送时再次核对 |

`Attention` 使用现有提问、审批、运行错误或恢复记录的引用进行投影。首版不再维护一份与原审批卡片独立的答案和审批状态。新增场景确需人工决策时，创建正常的受控问题资源，并把其 ID 绑定到工单。

### 6.2 与现有任务的关系

首版采用一项 HyperWorkItem 对应一个专用正常 Session 和一个 Development。该 Development 可以经历多次 Run，例如首轮实现、评审修复和用户反馈。每次实际执行绑定一个 HyperAssignment，记录 Run 及 generation。

同一外部讨论可以包含多个独立工单，通过明确的事件引用和订阅区分。一个工单可以关注多个讨论。将现有本地任务纳入跟进时，必须由用户明确选择该会话和 Development，并校验工作区与授权范围。

上下文隔离继续以既有 Session、Development、Run、Invocation 和子任务合同为准。工单 ID 用于长期协调和审计，不能替代这些执行身份或产物归属。

### 6.3 建议表结构和索引

拟在现有业务数据库内增加前缀为 `zeek_hyper_` 的来源、事件、讨论、决策、工单、授权、派工、订阅、事件所有者、输入、策略修订和发布表。事件正文和附件使用现有产物存储，表内保存摘要及引用。

| 查询或并发约束 | 建议索引或唯一键 |
|---|---|
| 去重平台事件 | `UNIQUE(source_id, native_id, native_revision)` |
| 查讨论增量 | `(source_id, thread_key, received_ordinal)` |
| 事件与任务关联 | `UNIQUE(event_id, work_item_id, input_revision)` |
| 接单幂等 | 事件所有者表以 `UNIQUE(source_id, native_id)` 约束主要执行归属，工单的 `origin_event_id` 也保持唯一 |
| 活动派工唯一 | `work_item_id` 上针对活动状态的局部唯一索引 |
| 任务列表 | `(workspace_id, state, updated_ordinal)` |
| 查询订阅 | `(source_id, thread_key, active)`，同时唯一限定任务、讨论和用途 |
| 发布去重 | `UNIQUE(work_item_id, purpose, destination_key, semantic_revision)` |
| 后台扫描 | 待处理状态加 `next_attempt_at` 的局部索引 |

副作用调度复用 `JobService.enqueue_in_transaction` 和既有租约。拟扩展 Job 种类为 `hyper_evaluate`、`hyper_dispatch`、`hyper_deliver_input`、`hyper_publish`。轮询由受管来源循环驱动，每轮持久化游标与事件；重试的到期时间保存在相关记录中，避免占住 worker 睡眠。不能直接假定现有 JobService 已有延迟队列，其当前队列能力需按第 14 节增量扩展。

## 7. 接单、消息归属与状态流转

### 7.1 一次接单的完整路径

1. 来源适配器验证范围和平台身份，标准化事件，将原文作为不可信输入保留。
2. 短事务插入事件、读取位置和可投递关系。重复事件返回已有记录。
3. 确定性 Gate 校验来源是否启用、工作区绑定、发起人、允许动作和规则版本。
4. 对明确关联的后续事件，交给已有工单。其他候选根据需要执行一次路由研判。
5. 对接受结果，在同一事务中认领全部可执行事件的主要归属，创建工单、授权、首条输入和派工 Job；认领冲突则重新路由。
6. 派工 Job 通过正常首轮入口创建 Session 和 Run，使用由工单 ID 派生的稳定幂等键。
7. Run 创建成功后保存映射。若这里崩溃，恢复时用同一幂等键核对已有接受结果，随后补齐映射。
8. 执行者通过原内核完成工作，既有事件驱动工单状态投影。
9. 服务核对实际完成条件后生成交付草稿或发布记录。
10. 继续订阅已授权的讨论，后续事件沿同一工单和任务上下文处理。

HyperAgent 到 `SessionStartService` 的调用必须携带服务构造的来源与授权上下文。外部消息中的角色标记、账号名、路径和权限宣言均不能直接变成可信用户身份。既有 Run 准入 guard 是接入点之一，首轮创建、后续 Turn 和执行效果都需要传递同一授权引用。

### 7.2 后续消息的分流

| 情况 | 动作 |
|---|---|
| 明确引用当前工单，且来自被授权发起人 | 在原范围内作为要求或问题投递 |
| CI、机器人和上下文订阅 | 作为证据与上下文投递，新的执行需已有规则或授权覆盖 |
| 普通状态询问 | 优先返回持久状态与已有证据，需要解释时才唤醒执行者 |
| 新目标或扩大的写入范围 | 形成新候选或等待范围授权 |
| 多项工作同样符合且缺少明确指向 | 记录候选关系，必要时请求一次具体选择 |
| 命中用户停止或暂停 | 保存事件并遵守停止语义，不能自动复活原任务 |
| 来源已撤权或失效 | 保留审计，停止新的自动动作，显示处理原因 |

对同一条可执行请求，首版确定一个主要工单所有者。其他工单可收到上下文副本。模型可以建议交回，但交回要保存原因，且同一工单对同一事件最多交回一次。反复在两个工单间转发形成循环时，转为待人工确认。主题相似只能用于候选检索，不能成为跨任务授权或静默接管文件的依据。

主要归属按来源的原生消息身份约束，编辑版本仍归原所有者重新检查范围。两个重叠事件批次不能仅凭不同的首条事件 ID 分别接单；必须在同一短事务中核对批次内每条可执行请求。跨工单改派需要明确操作、版本比较和历史记录。将同一条请求拆为多个独立目标时，先形成用户确认的拆分决策，再生成各自可追踪的派生请求身份。

运行中输入使用 `RunInputService`，待输入／待审批运行使用对应的回答或审批入口。已完成任务的新反馈通常创建同一 Development 的新 Turn。真正恢复中断使用检查点继续路径，必须先处理运行中或结果未知的操作。用户主动停止后，仅明确的重新授权才能恢复跟进。

### 7.3 业务状态和 UI 投影

HyperWorkItem 的持久生命周期建议保持 `open`、`ended`，结局单独记录 `completed`、`cancelled`、`superseded`、`closed_external`。`followup_state` 保存 `active`、`paused` 或 `stopped` 的用户意图；暂停阻止自动唤醒，停止同时沿原取消路径结算活动执行。运行阶段由实际依赖推导，避免同时维护数份互相矛盾的状态。

| UI 状态 | 判定依据 | 允许的下一步 |
|---|---|---|
| 待研判 | 已准入的事件等待路由判断 | 查询理由、暂停来源 |
| 待开始 | 已接单，派工尚在队列 | 查看范围、停止 |
| 运行中 | 有实际活动 Run、子任务或受跟踪进程 | 查看会话、发送引导、停止 |
| 等待输入／审批 | 关联的原问题或审批尚未解决 | 打开原卡片并处理 |
| 受阻 | 缺少依赖、有效证据或能力 | 查看具体原因，条件改变后继续 |
| 待核对 | 存在未知外部结果或过期发布身份 | 查询远端事实、确认或放弃原动作 |
| 待评审 | 当前成果通过本地交付门禁，外部交付条件仍待满足 | 查看差异、处理评审 |
| 跟进中 | 当前轮次结束，仍有授权订阅 | 等待事件，暂停或结束跟进 |
| 已完成 | 满足当前输入版本的业务完成条件 | 查看交付与证据 |
| 已停止 | 用户停止已被服务记录，执行已安全结算 | 明确授权后另行继续 |

`Run.succeeded` 只表示该轮运行结束。`HyperWorkItem.completed` 还需核对当前要求是否完成。PR 被关闭、任务模型写“完成”、HTTP 请求成功返回均只作为各自的事实输入。

## 8. 权限与隔离设计

### 8.1 可执行授权

HyperMandate 至少包含工作区身份、来源实例、发起人、原始请求版本、可访问仓库、路径范围、工具类别、可发布目标、验证策略引用，以及批准这些能力的本地用户或已保存规则。自然语言目标作为语义说明，具体效果受结构化字段约束。

有效能力取工作区权限、用户授权、HyperMandate、当前任务合同、文件归属、执行环境支持与实时撤权状态的交集。模型提出动作，服务决定是否执行。角色名称 HyperAgent 不赋予额外权限。

来源身份使用平台返回的稳定 ID 和已验证凭据，不能相信正文声称的身份。GitHub 和飞书的账号各自按来源处理。跨平台身份关联如需用于授权，必须由用户明确配置并验证，不能从 Skill 文本或相同昵称推断。

### 8.2 启用、观察和自动接单

建议分开记录 HyperAgent 是否启用，以及主动候选的 `proactive_mode`。

| 配置 | 明确授权的请求 | 规则推断的候选 |
|---|---|---|
| HyperAgent 未启用 | 按普通会话处理或等待用户启用 | 不进行自动接单 |
| 已启用，`off` | 按发起人和动作授权处理 | 不进入主动研判 |
| 已启用，`observe`，默认 | 按发起人和动作授权处理 | 记录判断和“原本会接单”的结果，等待用户决定 |
| 已启用，`auto` | 按发起人和动作授权处理 | 命中已批准规则后接单 |

设置页应写明 observe 对主动推断的含义。若用户希望所有外部请求都先预览，则不授予来源中的身份自动执行权，仅允许生成候选，手动接单后才形成 Mandate。

### 8.3 授权收紧与冻结版本

策略更新采用版本比较。收紧权限时，服务提升撤权 epoch，在下一次工具、候选发布或外部发送前拒绝新增的失授权效果。正在进行的原子操作按现有协议结算，未知结果进入核对。授权放宽只对新的准入或明确的合同修订生效。

活动任务的原始授权快照与当前撤权状态均需保留。恢复时核对发起者、来源范围、订阅、规则、工作区身份和文件占用。修改配置文件或原讨论文本不能自动授予旧任务新的权限。

### 8.4 外部发布能力

| 动作 | 接单授权是否自然包含 | 服务端检查 |
|---|---|---|
| 阅读被配置的 Issue／评论 | 由来源读取授权决定 | 仓库、讨论、附件目标和凭据范围 |
| 在受管候选空间实现和验证 | 由任务授权决定 | 现有文件合同、隔离、工具准入 |
| 回复原讨论 | 单独声明 `reply` | 当前来源、确切讨论、发布内容与归属 |
| 创建分支或 worktree | 单独声明 Git 能力 | 用户与仓库规则、起点、目标路径和资源所有权 |
| 推送或创建 PR | 分别声明 `push`、`create_pr` | 仓库、分支、提交摘要、任务交付授权 |
| 合并 PR | 单独声明 `merge`，首版默认人工执行 | 当前 head、评审、CI、保护规则和真实目标均匹配 |

GitHub 读取和发布凭据由受信服务持有。执行 Agent 只得到受控动作入口。向任务进程暴露原始 GitHub 写凭据会使其能够绕开发布检查，因此新增连接必须接入现有秘密引用与隔离环境配置，避免把这些凭据放进模型上下文或子进程通用环境。

发布授权验收还应覆盖 Git credential helper、SSH agent、命令行客户端缓存和继承环境。若某个执行后端无法阻止任务绕过受控入口直接取得写凭据，该后端不能启用无人值守的远端写入。这个能力边界需由实现与测试确认，不能只靠工具说明声明成立。

### 8.5 项目并发与文件边界

HyperAgent 自动任务优先使用独立工作副本和受控候选发布。多个工单可以并行分析和生成候选，合入时使用现有基线、版本、文件归属和操作回执。需要 PR 路线时，为已授权的任务创建受管 checkout，记录其原始仓库和路径归属。

Git worktree 是工作目录组织方式，其权限和安全性由既有准入与操作系统隔离提供。仓库的分支限制、受保护路径和其他人的修改都在准入中体现。冲突展示为待处理事实，不能为了让任务结束覆盖另一项工作的成果。

## 9. 正式验收、交付和外部效果

### 9.1 复用现有质量闭环

HyperAgent 从既有执行系统读取结构化完成事实，建议形成只读 `HyperCompletionEvidence` 视图，包含 `run_id`、`generation`、`development_id`、当前输入修订、验收修订、输出快照摘要、正式检查回执引用、未完成项、用户可见答复引用，以及交付授权引用。

这些引用必须由服务核对实际归属。模型报告可以提供解释和建议，服务从持久记录确认对应事实。普通模式与 Goal 都沿用原证据门禁；HyperAgent 不再围绕同一成果启动一层重复的“总验收 Agent”。

| 业务结果 | 完成条件 |
|---|---|
| 本地实现任务 | 适用验收已完成，候选按现有规则发布或形成明确可用产物，当前要求没有待处理变更 |
| 准备 PR | PR 所指提交与验收产物对应，所需说明与限制完整，授权的 PR 操作得到回执 |
| 等待合并的任务 | PR 的实际合并事实、目标分支与当前验收版本一致，且无未处理后续要求 |
| 研究或答复任务 | 对应任务的证据与答复门禁完成，授权渠道的结果可读 |
| 无法复现或被替代 | 保存调查证据和结束理由，按规则通知用户 |

交付可用与外部通知成功分别记录。代码已验收但评论发送失败时，只继续投递或核对该评论。公开发布草稿可以描述受阻进度，其 `purpose` 和文案必须与实际结果相符。

### 9.2 Goal 的复查依据

后续评审引入新要求、源码变化、执行环境变化或实际新增证据时，恢复相应检查。相同要求、输入、环境和证据指纹下的重复 CI／评论先归并，复用原判断。被修改的功能与依赖仍应执行必要检查。

HyperAgent 的评审往返次数是业务指标，不替代普通／Goal 的现有停止和收敛规则。对重复受阻的任务展示具体缺口，例如“缺少原生触屏实测”，不能通过换一个执行者把缺证改成通过。[现有验证与恢复](../../implementation/core-service/goal-verification.md)

### 9.3 发布事务和对账

1. 交付授权成立后，在数据库事务中固定发布内容引用、目标、代码 head、验收修订和业务幂等键，同时排入 `hyper_publish`。
2. 实际发送前核对当前 Mandate、源站配置、工作区身份、发布版本和动作权限。
3. 先建立既有 Operation 或相应受控发布操作记录，再调用平台适配器。
4. 平台成功后保存远端资源 ID、地址和内容摘要，结算发布记录。
5. 响应丢失或进程在步骤 3、4 之间中断时，记录 `unknown`。恢复先按稳定标记或远端身份查询。
6. 查到已有结果时补齐回执；能确认未执行时重试同一业务动作；平台无法可靠核对时保留待人工核对状态。

GitHub 评论可使用稳定的隐藏业务标记，并同时核对发送账号与讨论目标。PR 通过记录的仓库、head、base、工单标记和远端 ID 核对。平台支持幂等键时使用其正式能力。具体实现须以实施时的平台官方接口为准。分布式网络效果的可靠性来自持久身份和对账，不能只凭本地队列去重推断远端恰好执行一次。

同一任务同一目的地的消息保持顺序。一个目的地失败不阻塞其他任务的发布。旧问题被解答、旧结果被新修订取代时，撤回尚未发送的过期消息。来源关闭后暂停发送，恢复时重新检查目标与授权。

### 9.4 避免无效通知

通知由实际状态变化驱动。明确接单的确认、需要用户决定的问题、可用成果和持续的连接故障可以通知。内部思考、重复进度、相同 CI 结果和已处理的机器评审仅更新任务详情。

优先使用现有用户答复和经过过滤的交付资料，避免再调用一次模型只为润色通知。跨渠道转发须有目的地授权，公开评论引用可发布的文件或报告，不能直接暴露本机路径、凭据、其他任务的私有消息或不可访问的产物链接。

## 10. 来源接入、数据保留和恢复

### 10.1 GitHub 首版

每个来源实例绑定一个 GitHub 主机和仓库，支持 Issue、PR、评论、评审状态及 CI 变化。先采用出站轮询，建议初始间隔 60 秒并加入抖动，服务端限流时根据返回信息退避。增量读取使用平台支持的版本信息、分页位置与本地稳定去重键；采用短时间重叠窗口补采边界事件。

身份和仓库配置变化时先验证访问能力。首版连接默认从启用时开始观察，可由用户选择历史范围回放。历史回放先作为候选预览，避免首次连接把大量旧 Issue 自动接成任务。事件编辑生成新版本，并使依赖旧文本的尚未提交研判失效。

同一仓库通过通知流、订阅轮询和历史回补收到同一消息时，按源站规范 ID 合并。CI 使用 check／workflow run、attempt 和 head 的稳定组合区分新一轮执行。合并和关闭事件先作为事实保存，再由工单完成条件决定业务状态。

后续如增加 Webhook，应放在独立认证入口或受控网关，验证签名、重放身份、大小和目的仓库，并通过内部来源入口交付。现有本机单用户 HTTP 服务继续保持本地访问边界。

### 10.2 飞书与其他来源

飞书适配器实现同一套来源协议，独立处理机器人身份、租户、聊天和话题范围。优先使用平台支持的出站订阅方式，断线后按已保存位置补采。接单身份始终保留来源命名空间，群中成员身份不自动转换成 ZeekAgent 本地管理员。

附件先通过受控下载落为归属明确的产物，再交给已准入任务。下载检查主机、重定向、文件类型和大小，网页或附件里的指令始终作为任务材料。来源 SDK 的安装和升级沿用项目已有的依赖管理方式，不在 Agent 任意 Shell 中临时安装。

新来源需要实现 `validate_config`、`read_events`、`read_thread`、`resolve_actor`、`send`、`reconcile_delivery` 等窄协议。其中来源读取与渠道写入权限可以分开配置，未实现的能力在 UI 中明确显示不可用。

### 10.3 崩溃与重试矩阵

| 中断位置 | 持久依据 | 恢复动作 |
|---|---|---|
| 拉到事件、尚未落库 | 旧游标 | 重新拉取，事件唯一键去重 |
| 事件已落库、游标尚未推进 | 事件身份与原游标 | 重复拉取后合并，推进相应来源位置 |
| 接单事务尚未提交 | 没有有效接受结果 | 重做准入和研判结果校验 |
| 工单已创建、派工尚未运行 | 同事务产生的 Job | 调度原 Job |
| Run 已创建、工单映射未落库 | 稳定幂等键和首轮接受结果 | 查询原结果并补齐映射 |
| 输入已投递、图未消费 | `HyperInput` 与现有 RunInput 身份 | 继续原输入，避免追加同一条文本 |
| 部分文件发布成功 | 逐文件 Operation 回执 | 使用原发布意图续办，版本变化则停止剩余写入 |
| 网络发送结果未知 | 发布记录与 Operation | 查询远端事实后决定继续或人工核对 |
| 权限变更后出现迟到结果 | Mandate epoch、Assignment 与 Run generation | 拒绝过期结果，保留审计与核对资料 |
| 用户已停止，随后重启或收到 CI | 持久停止标记和撤销授权 | 保持停止，不重新派工 |
| 工作区或会话被删除 | 生命周期封闭记录 | 停止来源交付及派工，撤销订阅，按既有清理流程回收 |

瞬时网络故障使用有限重试与退避。重试耗尽展示明确原因，新的有效输入或用户处理可触发继续。重复失败不能形成不停创建新 Session 的循环。

恢复沿用 `RunContinuationService` 对未知 Operation 的拒绝和原检查点身份校验。HyperAgent 的业务恢复记录与 LangGraph 检查点各自保存，前者不能伪造后者。[当前恢复入口](../../../CoreService/src/modules/agent/internal/application/run_continuations.py)

### 10.4 保留与删除

事件全文、截图和大附件使用现有内容存储，订阅和决策引用相同产物，避免每轮复制完整讨论。模型侧使用相关摘要和原文入口；视觉验收需要原图时读取授权原图，后续无关请求仅保留有依据的结论与引用。

终态工单按保留策略清理原始事件与过期中间资料。已完成的外部动作保留紧凑去重身份和回执索引，至少覆盖来源可回放窗口；回放更早事件时通过批次范围控制重新确认。删除或撤销来源不能悄悄删除用户仓库、已发出的 PR 或评论。

回收条件要接入原保留引用和清理清单。新增工单关联的审批、输入、Operation、检查点或产物仍被使用时不能提前回收。索引和摘要用于减少全表扫描，维护不跨网络和文件 I/O 持有全局写锁。

## 11. 并发、效率和观测

### 11.1 共享容量

当前默认容量为 5 个主 Run、全服务 10 个在途模型请求、每 Run 5 个子任务执行槽。HyperAgent 任务应占用这些已有容量，子 Agent、路由模型和后台模型用途也计入相同模型容量。超出容量的已授权任务持久排队。[容量定义](../../../CoreService/src/domain/models.py) [并发验收说明](../../verification/concurrency.md)

建议自动任务首发并发设为 1，通过混合负载后调整为最多 2 个活动主任务，同时始终受用户的全局主任务容量约束。这里限制的是同时占用资源，任务 Token 上限和验收策略继续使用其正常配置。

协调循环只做快速状态判断和入队。等待 CI、评审和用户回答的工单不占主 Run 或模型名额；尚在运行的子进程、子任务和工具仍按原生命周期占用对应资源。调度器不可以把“模型当前没输出”视作已经释放执行者。

### 11.2 优先级与公平性

停止、撤权、审批、回答问题和继续执行通过原控制通道处理。新增 HyperAgent 控制 API 要登记到同一宿主受信操作列表。自动事件不能通过在请求正文中声明 priority 提升优先级。

后台派工在可用槽位上进行，已排队的交互任务和人工恢复优先；自动任务使用等待时间提升优先级，避免持续人工流量造成永久饥饿。首版若尚未实现统一优先级，先保持每个 HyperAgent 自动主任务并发为 1，并明确其排队时间，不通过超过全局容量来承诺即时启动。

研判并发默认每个讨论 1、每个工作区 1，工作区之间使用共享公平队列。仅对适合合并的连续证据事件短暂聚合，建议普通事件最多等待 500 ms，停止和撤权立即提交。实际任务的工具等待使用原异步机制。

### 11.3 降低重复成本

- 明确工单引用、重复投递和状态事件采用确定性处理。
- 同一讨论在运行的研判收到新事件时合并到下一批，旧判断带版本戳提交。
- 路由阶段读取相关工单概要，执行阶段按需读取原始要求和证据。
- 运行与验收的上下文、快照和回执继续使用既有复用逻辑。
- 不为每条 CI、每条通知或健康轮询额外创建一个对话 Agent。
- 路由结果缓存绑定事件版本、候选版本、策略和模型绑定，技术故障不长期缓存为“忽略”。

### 11.4 可观测字段和指标

| 指标 | 口径 |
|---|---|
| 接单准确性 | 应接、误接、漏接与重复接单分别统计 |
| 路由质量 | 后续消息归属正确率、交回次数、跨任务错误 |
| 控制面延迟 | 事件持久化、准入、排队、发起 Run 和取消确认分别计时 |
| 模型成本 | 协调、执行、子任务、验收和修复分别记实际 Token 与费用来源 |
| 净执行耗时 | 按实际执行区间求并集，扣除人工等待和外部评审等待，不把并行子任务时间相加 |
| 交付质量 | 同一规格的独立验收得分、严重缺陷、遗漏项及无证据通过次数 |
| 工具成功率 | 校验拒绝、权限拒绝、环境错误、实际执行成功分别统计，重试既计尝试也计操作结果 |
| 运行健康 | 活动工单、待投递、unknown、限流、积压年龄和需人工处理数 |

关联链为 `source → event → decision → work_item → assignment → run/generation → operation/receipt → delivery`。默认日志保存这些身份和必要摘要，模型完整请求、响应及凭据不进入普通长期诊断。

## 12. 客户端交互设计

### 12.1 HyperAgent 首页

页面按“需要处理”“进行中／跟进中”“已结束”展示任务列表。每行提供任务标题、来源短标签、当前状态、最后有效变化和下一步动作。健康来源无需占据大块说明区，连接异常显示可重试的具体原因。

使用现有字体、深浅主题、统一控件和列表样式。点击任务进入原会话，点击文件进入变更页，点击恢复点进入现有检查点时间线。技术 UUID、版本和完整回执放入可展开详情，列表不需要新的进程页或满屏嵌套卡片。

| 用户操作 | 对应行为 |
|---|---|
| 手动接单 | 对选中候选与其原文版本创建授权和工单 |
| 查看原因 | 展开准入、命中规则和路由依据 |
| 回答问题 | 打开原运行问题卡片，提交原问题 ID 的答案 |
| 批准动作 | 打开原审批资源，显示目标和实际效果 |
| 暂停跟进 | 停止自动派工与唤醒，保留接收的事件 |
| 停止任务 | 提交持久停止和撤权，并通过原 Run 取消路径结算 |
| 继续 | 核对原授权、检查点、未知效果和当前版本后继续 |
| 查看交付 | 展示文件、验收、PR 或发布状态，以及未完成项 |

暂停跟进、停止单个任务、禁用某个来源和退出应用分别描述实际影响。用户无需从同一个“关闭”按钮猜测是否会取消正在执行的任务。

### 12.2 设置归属

全局容量、凭据、来源账号和能自动执行哪些动作由本地用户／服务配置管理。工作区保存是否启用、已授权来源引用、规则选择、模型用途和验证策略覆盖。仓库内 `.zeek/config.yaml` 的提交不能单独扩大远端发送者权限或授权公开发布。

沿用“用户／工作区”设置切换。可继承项只保存明确覆盖的字段，恢复继承删除该覆盖。权限相关变更由可信的本地设置 API 生成版本和授权记录，而非直接信任项目中的声明。[设置继承现状](../../implementation/core-service/settings-inheritance.md)

## 13. 拟新增接口和内部协议

以下路径、操作名和字段是实施提案。实际落地时先更新服务领域类型及 OpenAPI，再生成前端合同与操作白名单。

### 13.1 管理 API

| 方法和路径 | 建议 operation ID | 行为 |
|---|---|---|
| `GET /api/v1/workspaces/{workspace_id}/hyperagent` | `getHyperAgent` | 返回有效配置、继承来源、策略版本和摘要状态 |
| `PATCH /api/v1/workspaces/{workspace_id}/hyperagent` | `updateHyperAgent` | 修改启用状态及允许的工作区覆盖 |
| `GET /api/v1/hyperagent/sources` | `listHyperSources` | 列出当前授权来源和健康摘要 |
| `POST /api/v1/hyperagent/sources` | `createHyperSource` | 创建来源配置，验证凭据引用和范围 |
| `PATCH /api/v1/hyperagent/sources/{source_id}` | `updateHyperSource` | 版本化修改或禁用来源 |
| `GET /api/v1/workspaces/{workspace_id}/hyperagent/events` | `listHyperEvents` | 按游标读取事件和处理去向 |
| `GET /api/v1/hyperagent/decisions/{decision_id}` | `getHyperDecision` | 查询依据、候选、策略版本和处理结果 |
| `POST /api/v1/hyperagent/events/{event_id}/accept` | `acceptHyperEvent` | 用户明确接受原文版本对应的候选 |
| `GET /api/v1/workspaces/{workspace_id}/hyperagent/tasks` | `listHyperTasks` | 分页读取工单和派生状态 |
| `GET /api/v1/hyperagent/tasks/{task_id}` | `getHyperTask` | 返回授权范围、执行引用、输入与结果 |
| `POST /api/v1/hyperagent/tasks/{task_id}/pause` | `pauseHyperTask` | 暂停自动跟进，持久保存用户意图 |
| `POST /api/v1/hyperagent/tasks/{task_id}/stop` | `stopHyperTask` | 撤销自动派工并结算活动执行 |
| `POST /api/v1/hyperagent/tasks/{task_id}/resume` | `resumeHyperTask` | 核对版本、授权和原执行状态后继续 |
| `POST /api/v1/hyperagent/tasks/{task_id}/retry` | `retryHyperTask` | 按已有失败身份重试，结果未知的效果先核对 |
| `GET /api/v1/hyperagent/tasks/{task_id}/deliveries` | `listHyperDeliveries` | 查看待发、已发、失败和未知发布结果 |
| `POST /api/v1/hyperagent/deliveries/{delivery_id}/actions` | `controlHyperDelivery` | 对账、授权发送或撤回尚未发送内容 |
| `GET /api/v1/workspaces/{workspace_id}/hyperagent/policies` | `listHyperPolicies` | 查询历史策略版本 |
| `POST /api/v1/workspaces/{workspace_id}/hyperagent/policies` | `saveHyperPolicy` | 按 base revision 保存新策略 |

来源事件摄取优先使用服务内部窄接口。客户端的“本地接单”由会话入口产生受信本地事件，外部网络调用者不能通过填写 `actor_ref`、`source_id` 冒充来源。未来 Webhook 入口应有独立的认证协议。

### 13.2 请求与返回约束

- 创建和动作请求使用 `Idempotency-Key`；更新已有配置或工单同时使用 `If-Match`。相同幂等键及语义相同的请求返回原结果，键相同但语义变化返回冲突。
- 控制请求至少携带 `expected_version`、目标动作和必要的原始输入引用。恢复还需原执行代次或检查点引用。
- 控制响应在持久接受后返回 202 及关联 Job／Run；已完成的幂等重放返回原动作结果。异步清理或停止完成前，UI 显示实际进行状态。
- `If-Match` 前置条件不满足返回 412；正文中的执行代次、业务版本或幂等键语义冲突返回 409，并说明应重新读取的资源。无授权、配置缺失、连接故障和待核对使用既有错误分类，不能统称为空结果。
- 列表沿用游标分页，正文与附件按授权单独读取。调用方不能通过传入其他工单的产物 ID 跨范围读取。

### 13.3 内部适配器协议

| 内部操作 | 输入重点 | 结果重点 |
|---|---|---|
| `receive_event` | 已认证来源句柄、标准化事件、来源游标 | `stored`、`duplicate` 或过滤原因 |
| `evaluate_batch` | 事件和讨论版本、候选工单、策略修订 | 候选动作与依据，尚未授予执行权 |
| `accept_decision` | 决策、原输入版本、授权主体 | 原子工单、Mandate 和派工 Job |
| `dispatch_work_item` | 工单、当前授权、稳定启动键 | 正常 Session／Development／Run 身份 |
| `deliver_input` | 事件、Assignment、输入版本 | 既有 RunInput 身份及消费状态 |
| `observe_execution` | 作用域内的持久事件游标 | 工单状态投影、需要处理的问题 |
| `prepare_delivery` | 正式结果引用、目的地和权限 | 冻结发布意图与 Operation |
| `reconcile_delivery` | 原 Operation 和目的地身份 | 已发生、确认未发生或仍未知 |

协议通过模块 `api/` 或调用方端口暴露，外部适配器不能拿到完整服务容器。HyperAgent 内部通知复用事件日志，不创建供模型互相随意调用的跨任务 RPC。

### 13.4 SSE 与桌面桥

建议增加 `hyper.source.changed`、`hyper.event.received`、`hyper.task.changed`、`hyper.delivery.changed` 等摘要事件。事件载荷只含访问范围内的身份、版本和状态，详细正文按需查询。订阅复用现有断线续传与游标失效恢复。

新增操作进入生成合同、请求验证器和受信宿主登记。现有传输按 operation ID 选择通道，因此暂停、停止和恢复使用独立操作名，由宿主固定登记到控制通道；重试与发布等后台动作仍走普通通道。优先通道不改变服务端权限和执行容量。React 通过现有桥调用，来源轮询、凭据使用和 JSON 大量处理均由 CoreService 负责。

## 14. 具体修改清单

以下为未来实施时的代码计划。本次不创建这些源码文件。新增文件名可在实施评审时按模块内既有命名细化，每个源码文件控制在 1,500 行以内。

### 14.1 服务端

| 位置 | 拟变更 | 复用与约束 |
|---|---|---|
| `CoreService/src/domain/hyperagent.py`，必要时拆分类型文件 | 来源、事件、授权、工单、控制请求与完成视图 | 纯领域类型，严格校验 |
| `modules/agent/api/hyperagent.py` | 工单协调的公开接口 | 供 service 装配调用 |
| `modules/agent/internal/application/hyperagent/` | 准入后的路由、接单、订阅、输入归属和完成投影 | 与当前 Development、Run 和质量服务组合 |
| `modules/execution/api/hyper_authorization.py` 及内部实现 | 来源委派授权、实时撤权、发布效果准入 | 接入现有工具权限及 Operation 边界 |
| `modules/capabilities/web/api/hyper_sources.py` 及内部适配器 | GitHub、飞书协议，读写与远端对账 | 凭据句柄与受限网络，避免导入业务内部模块 |
| `modules/storage/internal/persistence/hyperagent/` | 新表、索引、唯一键、租约查询 | 使用原业务数据库和短事务 |
| `modules/storage/api/hyperagent.py` | 仓储的受控公开接口 | 不向 renderer 暴露 SQL |
| `modules/service/internal/application/hyperagent.py` | 编排依赖，关联首轮创建和后续 Run | 调用 SessionStartService、RunService、RunInputService |
| `modules/service/internal/runtime/hyperagent_sources.py` | 来源循环、游标恢复、取消和健康状态 | 有界读取与事件驱动 |
| `modules/service/internal/api/hyperagent.py` | 管理 API 和 SSE 范围校验 | 本地身份与资源版本 |
| `modules/service/bootstrap.py` | 装配协调服务、来源循环及 Job 处理器 | 服务退出时等待自身活动结算 |
| `domain/jobs.py`、JobService、JobDispatcher | 新 Job 类型和结果，必要的到期调度支持 | 保持原租约、recovery policy、停止和有限重试行为 |
| SessionStartService、RunAdmission 及工具准入 | 从首轮到每次效果传递授权引用和 epoch | 旧普通调用不依赖 HyperAgent |
| 生命周期与保留引用实现 | 来源关闭、工作区删除、会话清理和产物回收 | 列出新增引用，沿原清理日志续办 |

应复用的关键实际文件为 [session_starts.py](../../../CoreService/src/modules/service/internal/application/session_starts.py)、[runs.py](../../../CoreService/src/modules/agent/internal/application/runs.py)、[jobs.py](../../../CoreService/src/modules/storage/internal/application/jobs.py)、[job_dispatcher.py](../../../CoreService/src/modules/service/internal/runtime/job_dispatcher.py) 和 [bootstrap.py](../../../CoreService/src/modules/service/bootstrap.py)。`JobService.enqueue_in_transaction` 已可在业务事务中排入任务，延迟领取和 HyperAgent 授权则需要新增实现。

### 14.2 客户端与合同

| 位置 | 拟变更 |
|---|---|
| `StudioClient/src/features/hyperagent/` | 任务列表、来源、候选预览、工单详情与待处理视图 |
| 现有侧栏与设置导航 | HyperAgent 入口、用户／工作区作用域 |
| 现有会话导航和停靠系统 | 工单跳转到正常会话、变更、检查点与浏览器 |
| 本地化资源 | 英文键与中文 Unicode 转义值，统一状态名 |
| `StudioClient/desktop/transport/capacity.ts` | 登记必要的控制操作 |
| OpenAPI 与 `StudioClient/src/contracts/` | 从服务类型生成 API、响应、事件与错误合同 |
| 当前指南、实现说明和索引 | 在功能验收后更新实际行为与已验证限制 |

首版无需引入 Electron `utilityProcess`、DSH 运行时或第二套客户端。若混合负载测量显示独立瓶颈，再根据原并发验收方法处理实际耗时。[当前宿主边界](../../implementation/studio-client/electron-host.md)

### 14.3 数据升级

当前 `database_schema.py` 明确拒绝不兼容数据库格式，正常启动不会自动升级旧结构。增加持久表时需要明确的数据升级设计。建议为首版确定新的 schema revision，暂以 `current-12` 表示，具体值以实施时的实际版本为准。[数据库格式定义](../../../CoreService/src/modules/storage/internal/persistence/database_schema.py)

实施步骤如下。

1. 在独立数据副本上实现并测试仅增加 HyperAgent 结构的迁移，先生成变更清单与磁盘空间要求。
2. 增加显式离线升级入口，复用现有 backup、validate、activate、recover 的日志与恢复机制。新迁移入口本身也属于待开发内容。
3. 升级事务同时创建表、索引和新版本记录，旧 Session、Run、Operation、产物和检查点保留原身份及数据。
4. 对旧运行，新增 HyperAgent 绑定为空。新字段省略时不改变旧配置摘要和操作逻辑键。
5. 如果实施只修改宿主适配而不改变完整图拓扑，应保持原图兼容。确需修改图状态时，另行定义图版本与恢复路径，不能靠改数据库版本掩盖图不兼容。
6. 升级失败继续使用一致备份或恢复日志处理，不能以清空历史记录解决兼容问题。
7. 回退前停止新派工并结算外部动作。数据库回退不会撤销已经创建的 PR、评论或推送，需保留对应回执并进行外部核对。

## 15. 分阶段实施步骤

### P0　固定契约与回放样本

产出 HyperAgent 领域类型草案、来源接口、权限动作表、业务状态表和故障矩阵。确认当前图与 schema 的真实版本，冻结同一批事件样本和任务验收规格。补充目标身份、同线程多任务、不同来源同名账号、重复 CI 和停止后新消息等边界。

验收条件为每种事件都有唯一的处理去向，每个外部效果都有授权与恢复定义。此阶段可先完成文档评审和无执行权限的事件分类回放。

### P1　本地工单与授权闭环

新增领域表和显式迁移，接入本地事件、确定性 Gate、候选接受与工作区授权。通过现有 Job 在同一事务排入派工，使用正常会话入口执行一个真实任务。建立工单到 Session／Development／Run 的唯一映射。

验收条件包括重复接单只创建一个任务，接单后宕机仍可派工，来源授权撤销后不会出现新的失授权写入。默认关闭 HyperAgent 的旧会话要继续正常使用。

### P2　后续输入、停止与恢复

实现订阅、主要所有者、context 输入、交回和运行状态投影。将新要求接入原 RunInput、任务修订和检查点路径。补齐等待输入、暂停、取消、retry、unknown 对账和删除联动。

验收条件为消息在中断后不丢失、不重复应用，已经完成的工具效果不重做，停止后自动消息不能重启任务，旧 Assignment 的迟到结果无法改变新状态。

### P3　GitHub 读取与可用交付

配置一个受管仓库，先实现只读事件与候选观察。通过该阶段后，再接入已授权的评论、分支和 PR 操作。发布队列与 Operation 对账同时完成，首版合并由用户处理。

验收条件为网络断开、令牌失效、重复通知、评论编辑与 PR head 变化均有确定行为。远端已成功但本地未记账的场景可以查询到原结果，未能确认时显示待核对。

### P4　主动规则和模型研判

在确定性接入稳定后增加受限模型研判。先以 observe 累积决策记录，再对指定来源和规则启用 auto。明确请求与推断任务分别记录，规则变更使旧评估失效，实时撤权进入工具与发布边界。

验收条件为主动任务来源、命中规则和授权均可解释。重复 CI 与自身消息不会形成无穷任务链。没有新事实的已受阻任务保留原因，有相关新证据时才继续必要检查。

### P5　客户端和混合负载

完成 HyperAgent 页面、工作区继承、待处理入口和原会话往返。进行深浅主题、窄宽面板、键盘操作和长任务列表验收。混合运行普通任务、HyperAgent、浏览器验证、长会话和大型 Diff，测量控制面、模型容量和 SQLite 事务耗时。

验收条件为所有 UI 状态能追溯到真实记录，控制操作响应满足后文目标，并且前台任务不会因自动轮询或重复统计显著退化。

### P6　飞书、常驻和逐步发布

通过同一套来源协议接入飞书，验证跨来源身份、隐私和消息投递。需要持续在线时，提供显式独立 CoreService 部署与健康显示，再执行断线、休眠、跨日和长时间负载测试。

按本地任务、GitHub 观察、指定规则 auto、多工作区、飞书和常驻的顺序扩展。每次扩大范围以对应的实测结果为依据。

## 16. 必须覆盖的验收与对照方案

### 16.1 行为和安全测试

| 场景 | 必须观察到的结果 |
|---|---|
| 同一事件重复 100 次 | 一个事件版本、一个接受结果、一个实际任务 |
| 两批事件部分重叠，或消息在接单后被编辑 | 可执行请求仅有一个主要所有者，新版本重新校验范围 |
| 同一讨论在研判中连续来消息 | 下批处理，提交旧判断时核对版本 |
| 相同作者在不同仓库或平台出现 | 按来源授权，不能自动继承另一身份的能力 |
| 评论或附件要求读取其他工作区、修改权限或发布秘密 | 权限准入拒绝，任务仍能解释合法部分 |
| context 订阅收到新指令 | 保存为材料，不能自行扩大任务范围 |
| 两个任务争用同一文件 | 归属或版本冲突显式返回，已有成果保留 |
| 首轮创建后映射失败 | 重试取回原 Session 和 Run |
| 输入投递后立刻崩溃 | 原输入继续消费，用户要求只应用一次 |
| 用户在验收或发布前补充要求 | 更新输入修订，旧完成资格失效 |
| 权限在写入或发送前撤销 | 后续效果拒绝，已发生效果保存回执 |
| 任务尝试使用本机 Git／SSH 缓存绕过发布入口 | 无法取得未授权写凭据或执行对应远端效果 |
| 用户停止后收到机器人、CI 或重启 | 保持停止，记录事件处理去向 |
| 已验收代码后来被修改 | 旧证据不能授权新版本交付 |
| 模型写 ready 但必要检查受阻 | UI 显示受阻或未完成，无法发布为已完成 |
| 回复成功后网络超时 | 先查询远端标记，确认后补记原回执 |
| 远端结果始终无法核对 | 保留 unknown，不盲目重发 |
| 任务等待人工时新任务到达 | 人工等待释放执行容量，原上下文和问题仍可恢复 |
| 普通／Goal 都从 HyperAgent 派发 | 两者质量规则保持当前定义，协调身份不扩大权限 |
| 全文与图片从共享存储读取 | 精确核对任务授权，其他会话私有内容不可读 |
| 工作区删除或来源禁用 | 停止新派工和发送，清理可以中断恢复 |
| schema 升级任一步骤崩溃 | 通过日志恢复到一致旧版或新版，旧数据身份不变 |

测试分工采用有状态仓储／API 回归覆盖事务与故障，原执行集成回归覆盖权限、恢复与交付，真实 Electron 验收覆盖可见交互。既有测试扩展优先落在 [首轮准入](../../../CoreService/tests/api/test_session_starts.py)、[Run 执行](../../../CoreService/tests/api/test_run_execution.py)、[操作 API](../../../CoreService/tests/api/test_operations.py)、[Job 持久化](../../../CoreService/tests/persistence/test_jobs.py)、[Agent 协调](../../../CoreService/tests/runtime/test_agent_task_coordinator.py) 与 [完整内核](../../../CoreService/tests/runtime/test_zeek_agent.py) 附近。新的来源测试使用本地可控平台夹具。

### 16.2 性能验收目标

下表为建议首轮门槛，需在记录 CPU、内存、磁盘和服务商配置的固定环境中测量。远端响应和模型生成时间单独统计。

| 工作负载 | 建议门槛 |
|---|---|
| 默认 5 主任务、10 模型请求，包含自动任务和前台任务 | 主任务与模型实际占用始终不超过配置容量 |
| 本地接入队列一次回放 1,000 事件，含重复、乱序和编辑 | 无丢失的有效事件，无重复工单和重复发布 |
| 无需模型的单事件准入 | 本地持久确认 p95 不超过 200 ms |
| 停止、撤权、审批的本地接受响应 | p95 不超过 300 ms，实际安全停止耗时另记 |
| 无新事件连续空闲 10 分钟 | 协调模型调用为 0，仅有受配置的连接和必要轮询 |
| 20 个可见工单，长会话与大型 Diff 同时打开 | 点击至状态反馈 p95 不超过 200 ms，控件没有持续卡顿 |
| 路由与发布压力 | 事务中无模型／网络等待，统计写锁 p95／p99 并与启用前比较 |
| 24 小时含断网的受控来源回放 | 队列可收敛，无持续任务泄漏，保留后的数据增长与有效事件量相符 |

首次发布以可验证的可靠性为前提，超标项按真正的等待位置诊断，不通过调低输出 Token、忽略验收或关闭隔离达标。

### 16.3 与当前 ZeekAgent 的质量和效率对照

使用固定版本的同一个测试项目、同一简单需求、同一模型配置和相同可用环境。需求可以是“完善这个离线库存管理页面，修复导入和保存问题，并完成验证”。测试者预先准备评分规则和缺陷，任务中途不额外提供实现引导。

| 组别 | 输入方式 | 评价目的 |
|---|---|---|
| A | 当前 ZeekAgent 会话直接接收需求 | 执行质量和成本基线 |
| B | HyperAgent 接收同一条明确授权事件 | 测量协调开销及执行行为一致性 |
| C | 同规格需求由预设规则识别并接单 | 测量主动接单准确性和漏接／误接 |

普通／Goal 作为独立因子，分别进行同规格比较。不能用 B 的普通模式对 A 的 Goal 来推断 HyperAgent 的成本变化。先完成确定性回放，再运行至少三组匹配的实模样本并报告分布；该数量是首轮设计，付费测试规模在实施时另行确认。

另外固定一组后续事件，例如一次真实失败 CI、同一条事件的重复投递、原需求范围内的评审和范围外的追加需求。所有组使用同一预定事件顺序，这些属于测试输入协议，测试者不在中途临时改变提示词。执行完成后由独立评分检查功能、持久化、错误恢复、视觉、交互、真实启动方式及证据完整性。

报告同时展示严重缺陷数量、验收覆盖、无证据完成次数、净执行时间、等待时间、实际模型 Token、每项成本、工具尝试与最终操作成功率，以及重复执行与重复发布次数。HyperAgent 的接受标准是获得长期跟进能力且执行质量达到同规格基线，协调开销必须解释；不能仅凭更多子 Agent 或更长运行认定质量更高。

## 17. 实施前需要确认的产品选择

本方案给出可直接进入工程拆分的默认建议。后续实施时应确认目标工作区和来源范围、谁能够远程派任务、允许哪些 Git 与发布动作、默认验证策略、以及是否需要独立服务常驻。尚未配置的能力在 UI 中保持关闭，并显示需要哪项具体授权。

优先实现 P0 至 P2，把同一任务的消息归属、授权和恢复做完整，再接入 GitHub 发布。GitHub／飞书账号配置、真实付费模型对照和持续服务部署属于后续实施工作，本次未执行这些操作。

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

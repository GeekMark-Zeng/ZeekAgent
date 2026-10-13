---
status: current
reviewed: 2026-10-13
---

# Agent 执行与协作：当前实现

状态：当前实现。核对日期：2026-10-13。此页以当前源码为准；历史 Build v36–v41 的兼容路由、默认值和阶段限制已不适用。完整接口参数见[模式 API](../../reference/api/build-modes.md)和[异步任务 API](../../reference/api/async-agent-tasks.md)。

## 框架与任务身份

外层使用 LangGraph `StateGraph`，模型/工具循环由 LangChain `create_agent` 执行，原生 SQLite Saver/Store 提供检查点和长期状态。没有另一套自定义 ReAct 引擎，也没有引入 Deep Agents SDK。

会话保存当前模式，Turn 表示用户提交，Run 表示一次执行。开发目标另外使用 `development_id`：继续、修复和安全模式切换可以沿用同一目标；独立新目标建立新的归属边界。配置摘要、运行代次、开发执行序号和幂等身份用于拒绝过期派发，不是退役软件格式的兼容机制。

## 当前主图流程

```mermaid
flowchart TD
    S[START] --> C[context：历史、来源和验证基线]
    C --> I{是否启用意图阶段?}
    I -->|是| IA[intent：结构化意图]
    I -->|否| P[prepare]
    IA --> P
    P --> PO{是否仅请求计划?}
    PO -->|是| PL[可选显式只读专家，然后 planner]
    PL --> PD[plan_done]
    PD --> E[conclude / END]
    PO -->|否| D[dispatch：可选明确提及的专家]
    D --> A[agent：原生模型和工具循环]
    A --> T{UltraBuild 子任务是否已结算验收?}
    T -->|否| W[处理结果／阻塞，或内部等待并自动唤醒]
    W --> A
    T -->|是，或无任务协调器| X[executed]
    X --> V[verify：选择适用检查与有界补救]
    V --> R{是否实际执行验证?}
    R -->|是| F[prepare_response / response：只读结论]
    R -->|否| E
    F --> E
```

图中意图阶段、显式专家、任务协调器和验证子图均按本次冻结配置启用。没有验证阶段时实施结果直接进入 `conclude`。启用意图时，只有 `decision.plan_only` 才进入独立 planner；`needs_plan` 不会强制让所有复杂开发任务先跑一整轮计划。Plan 模式的工具权限仍独立限制实施。

## 模式与角色目录

| 模式 | 内部标识 | 写入和协作边界 |
|---|---|---|
| Build | `deepbuild` | 主 Agent 负责实现，可同步使用只读专家；不派发独立 developer 写入者 |
| UltraBuild | `ultrabuild` | 主 Agent 判断收益；有工作区且通过任务准入时，支持精确文件 developer 任务及同步／持久异步专家 |
| 规划 | `plan` | 只读分析与 `.plan/` 的 `write_file` 例外；不实施代码 |

新会话默认 `deepbuild`；全局设置可修改默认。活动任务通过安全交接接口切换 Build/UltraBuild，收束已获准效果并保留原负责人、任务合同、检查点、耗时和修复预算；切回 UltraBuild 可以恢复原负责人。非活动会话更新模式后，后续任务继承选择。

当前内置角色九种：主 Agent 为 deepbuild、ultrabuild、plan；子 Agent 为 developer、code-reviewer、architect、tester、researcher、devops。有效目录可以包含用户/项目覆盖；列表中的角色并不全部对每个主模式开放。

| 主模式 | 当前内置委派允许列表 |
|---|---|
| UltraBuild | developer、code-reviewer、architect、tester、researcher |
| Build | researcher、tester、code-reviewer |
| Plan | code-reviewer、architect、researcher |

子 Agent 不再向下委派。角色声明是许可上界，实际派发仍校验本次冻结绑定、当前启用状态、会话权限、父限制和任务文件范围。

## 同步、异步与动态协调

`delegate_task` 适合等待一个独立报告；有工作区执行根且任务协调器可用的 UltraBuild 可选择同步或持久异步，并使用统一任务执行通道。`start_agent_task` 适合有明确目标、验收、非目标、依赖和精确文件范围的工作，接受后立即返回持久句柄，服务调度器管理 worker。

无工作区的 UltraBuild 专家委派仍走普通同步子图；不能因参数支持 `execution_mode=async` 就宣称已启动持久后台任务。Build 的新专家委派为同步只读；安全交接后查看、接管和验收既有 UltraBuild 任务，与新建异步任务是不同能力。

并行不是每个任务的必经阶段。单文件、微小或接口强耦合任务可以由主 Agent 完成；独立组件在契约清晰、文件互不重叠且确有工作量时适合同时派发。当前无硬编码“复杂度达到某分数才派发”的阈值。

每个子任务有稳定 `task_id`、独立 Invocation/检查点、状态修订和有界结果。文件归属限定整个开发任务；任务完成不自动把文件交给另一个 developer，补救优先回原负责人。消息仅补充上下文和指导，不能扩大授权或改变原任务合同；交付 `succeeded` 与验收 `accepted` 分开。

主 Agent 可继续独立工作，并先处理已完成或受阻的任务，不必等整批结束。没有独立工作时保存内部 `agent_tasks_wait` 检查点，释放主执行槽，由持久任务事件自动唤醒。Run 保持活动并标记 `awaiting_children`，与用户提问、手动暂停不同。

子任务只接收契约、必要上下文、明确附件和已验收直接依赖，不自动接收兄弟 Agent 完整历史。消息在安全模型边界消费，检查点确认之后才记为送达。租约、心跳和递增令牌阻止过期 worker 继续写状态、检查点或文件。

默认 `limits.subagents_per_run=5` 是同时子 Agent 容量，主 Agent 不计入；不是整轮总调用次数。全服务 `concurrent_model_requests=10` 另约束主/子/辅助请求。提高容量是否提速取决于任务切分、模型延迟、环境和验证，不保证固定收益。

调度在建立 worker 前预留共享名额。就绪队列优先推进较长依赖路径、更多下游，并以首次持久事件排序；连续被超越三次的就绪任务优先，计数在协调器重启后重新累计。未启动任务仍在持久队列，可继续被重新排序；每次完成及时补充可运行任务。依赖必须已验收，不能用优先级跳过。

`get_agent_tasks` 不指定 ID 时返回有界摘要；指定 `task_ids` 才返回完整结果和验收条件，避免每轮查询复制所有交付正文。developer 返回 `DeveloperReport`，逐项覆盖合约的 `criterion-1` 等条件标识，提供进程引用、发现和风险。服务核对引用进程的任务、运行代次、执行 epoch、Invocation 及真实结果；`ready` 只是可验收的交付声明，主 Agent 的 `accepted` 仍独立存在。

## 验证、修复与最终完成

验证按真实变更、用户要求和 `pipeline.verification` 配置选择适用检查。默认检查可涵盖 tester 与 code-reviewer；纯文档变更无需强行执行代码测试。无检查、关闭或不适用都保存跳过原因。

当前开发模式的验证 helper 使用只读输入和独立验证环境，不修改实时源码。UltraBuild 可以并行检查；其余执行通道仍采用保守顺序。最终验证以稳定整合后的内容为准，不能用排除了未完成子任务的局部快照回执代替。

`run_validation` 当前仅支持 Windows 的 `trusted_local` 原生隔离。Linux 或 `isolated` 容器后端明确受阻，不自动回退宿主；主 Agent 可在写入收束后通过符合当前后端与权限规则的命令补证，未执行的必要检查保持 blocked。

Windows 验证命令在启动前遇到环境故障时，保存结构化阻塞请求，验证图转入主 Agent 的专用协调执行步骤。主 Agent 只可审查并执行原检查命令，按当前权限使用正常执行或精确审批；全部写入者必须收束，文件锁覆盖执行与结算，原文件负责人不变。结果回到同一检查独立验收，拒绝、未知结果或过期快照不能通过。此步骤不占用代码修复次数，相同环境请求不循环协调，模式交接保留处理进度。具体边界见[并行命令与验证环境](concurrent-commands.md)。

报告绑定文件快照、检查合同摘要、输入依赖、配置与真实进程回执。每项检查默认 `required=true`；服务根据路径和启用配置决定是否适用，必需检查的模型 `skipped` 会转为 `blocked`。只有配置为 `required=false` 的检查允许跳过。`requires_process` 的通过结论须有合法、成功且范围适用的 Process；即使本轮没有改文件，已请求的检查也不能在没有直接文件或进程证据时宣称通过。

主 Agent 或已验收子任务的实施回执可成为候选证据，包括同一开发目标的已结束执行段。子任务回执须同时匹配最新执行 epoch、任务固定基线、Invocation、Run 代次、完整快照和捕获策略；未验收、恢复后旧代次、其他开发目标和变化输入都不能复用。候选不自动证明覆盖，验证者仍独立判断源码、测试和外部环境；退出码 0 本身不证明充分验收。

修复后只重做失败、受影响或过期检查。进程报告仍在任意文件变化后失效；没有凭模型提供的依赖列表缩小命令检查范围。对同一不可变快照对的比较在验证图内复用，避免多个并行检查重复读取相同清单。检查说明、要求等合同摘要变化时，即使文件不变也重新验证；交接不会盲用旧要求的报告。

必要补救服从现有 `max_repairs`，默认 3、允许 0–3；同一任务安全交接不重置预算。主 Agent 或原 developer 在原文件归属内修复，不另开一个越权写入者。缺少环境、证据或稳定输入时保留 blocked/failed，并通过明确决策处理未完成验证；不会无限重复相同证据。

报告类型按任务区分：验证专用任务返回 `VerificationReport`，developer 返回 `DeveloperReport`，普通只读咨询仍可返回自然语言摘要。若结构化任务返回 Markdown 或非法结构，格式中间件最多再请求两次，保留任务、已有摘要、协调/切换指导和不可变事实，只对工具证据做有界投影；不重读写文件或重跑命令。首报没有有效结构化状态锚点时，格式补救不能凭空给出 `passed`/`ready`，只能保留受阻与证据，等待后续真实验证；格式合法不表示结果正确。

最终 `response` 只汇总记录，不执行新工具。Run 回复结束不自动表示开发目标完成：开发结算检查最新必需清单及其证据；必需检查必须通过，只有显式可选检查可跳过。缺失、过期、失败或受阻都保持目标未完成。用户选择带限制结束时可收到最终答复，开发任务继续保持 `paused`，保留归属和后续处理入口。

普通继续执行也保留同一开发任务先前未满足的验证义务：只回答问题、空 `reports`、无关检查通过或可选跳过，都不能悄悄清空旧失败并释放文件占用。结算层读取同一任务/会话的持久阶段，按准入顺序逐项处理；后续新执行的同名有效通过记录可解除，检查说明可以按新冻结配置更新。中断且没有有效报告的阶段须经后续实际完整验证解除。这一结算不发模型请求，不要求每条信息性回复重新验证；其他开发任务的历史不会混入。

当前自动验证仍集中在普通开发任务验收之后，没有自动建立组件交付验证 DAG。任意命令依赖闭包、完整写时复制快照和 Provider RPM/TPM 感知调度也尚未实现。测量与环境限制见[本轮优化记录](../../verification/core-service/ultrabuild-optimization-2026-10-13.md)。

## 源码入口与验证边界

| 入口 | 职责 |
|---|---|
| [main_graph.py](../../../CoreService/src/runtime/main_graph.py) | 主图、可选 planner、协调边界与最终答复 |
| [agents.py](../../../CoreService/src/builtin/agents.py) | 角色、工具及委派允许列表 |
| [agent_task_tools.py](../../../CoreService/src/runtime/agent_task_tools.py) | 契约准入、消息、恢复与验收工具 |
| [agent_task_scheduler.py](../../../CoreService/src/runtime/agent_task_scheduler.py) | 异步 worker 生命周期 |
| [verification_graph.py](../../../CoreService/src/runtime/verification_graph.py) | 检查选择、失效、有界补救 |
| [development_completion.py](../../../CoreService/src/application/development_completion.py) | Run 与开发目标完成的区别 |

详细阶段证据见[历史异步实施](../../history/core-service/build-mode-evolution.md)、[历史效率分析](../../history/core-service/build-efficiency.md)、[验证报告故障](../../history/core-service/features/verification-report-recovery.md)。它们的日期、旧默认值和工具版本仅表示当时实现。当前机制测试不等于真实模型小游戏的固定耗时改善，也不表示远程分布式任务、真实账号或全部宿主平台已验收。

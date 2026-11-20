---
status: current
reviewed: 2026-11-07
---

# 可复用完整 Agent：实际接口、作用域与恢复

ZeekAgent 直接使用 LangChain/LangGraph，实现自己的 `create_zeek_agent`，没有引入 Deep Agents SDK。会话和 workflow Agent 节点共用完整执行图；内部工作 Agent 仍执行有边界的叶子任务，不递归开启另一套验收流程。设计边界见[执行设计](../../design/architecture/agent-execution.md)。

子任务的用户回答与技术交接分开保存：同一次完成请求提供 `user_answer`，客户端只展示用户回答，协调与恢复继续使用内部事实报告；成功返回受阻报告与执行崩溃明确区分。参见[子 Agent 输出通道](agent-output-channels.md)。

接收版本栅栏、产物的显式输入授权、任务事件去重和增量状态查询见[多 Agent 通信与权限边界](multi-agent-boundaries.md)。

Coding 交付同时考虑功能、视觉和交互完成度。主实现与既有综合验收共享标准，不新增固定角色或阶段；会话窗口计数也已从单次请求观测中分离。参见[会话窗口与 Coding 产品交付质量](conversation-window-and-product-quality.md)。

## 实际代码边界

| 位置 | 职责 |
|---|---|
| `zeekagent.create_zeek_agent` / [agent/runtime/zeek_agent.py](../../../CoreService/src/modules/agent/internal/runtime/zeek_agent.py) | 公共工厂；声明输入、内部状态、公共结果、运行上下文，编译完整原生图 |
| [agent/runtime/agent_runtime.py](../../../CoreService/src/modules/agent/internal/runtime/agent_runtime.py) | `ZeekRuntime`、`AgentExecution`、`AdmittedAgentRun`；每次调用拥有独立的服务准入，不把 Run、模型连接、工具或用户决定缓存在图中 |
| [agent/runtime/agent_execution.py](../../../CoreService/src/modules/agent/internal/runtime/agent_execution.py) | 组合现有执行服务：上下文、实现、任务结算、验证、修复、交付授权和输出 |
| [agent/runtime/driver.py](../../../CoreService/src/modules/agent/internal/runtime/driver.py) | 会话宿主：运行接收、资源打开、取消、事件投影、检查点及公共工厂调用 |
| [agent/runtime/workflow_agents.py](../../../CoreService/src/modules/agent/internal/runtime/workflow_agents.py) | workflow 宿主适配：冻结输入、节点权限、业务输出 Schema，调用同一公共工厂 |
| [agent/runtime/agent_invocation.py](../../../CoreService/src/modules/agent/internal/runtime/agent_invocation.py) | 共用的 Invocation / Attempt、模型连接、原生事件及失败结算生命周期 |
| [agent/runtime/task_executor.py](../../../CoreService/src/modules/agent/internal/runtime/task_executor.py) | 通用工作任务注册、冻结子配置和检查任务调度；保留独立检查点、租约和候选空间 |
| [agent/runtime/agent_task_scope.py](../../../CoreService/src/modules/agent/internal/runtime/agent_task_scope.py) | 同一个持久调度器的节点视图；限定本节点的任务、消息、等待、接收及恢复 |
| [agent/runtime/workflow_scope.py](../../../CoreService/src/modules/agent/internal/runtime/workflow_scope.py)、[agent/runtime/workflow_snapshot_inputs.py](../../../CoreService/src/modules/agent/internal/runtime/workflow_snapshot_inputs.py)、[storage/persistence/workflow_reservations.py](../../../CoreService/src/modules/storage/internal/persistence/workflow_reservations.py) | 节点冻结输入、已验收输出合成、明确写范围、兄弟节点占用冲突及结果未知保护 |

已删除旧 `main_graph.py` 工厂、workflow 专用 `workflow_task_gate.py` 和 `workflow_task_tools.py`。`WorkflowAgentRunner` 不再继承 `TaskExecutor`。任务结算在共同图节点中完成，不再用 `after_agent` 追加“尚未完成”消息把模型拉回旧路径。共享任务工具使用同一注册入口、Schema、示例和校验。

`repair.py`、`verification_execution.py` 和摘要模型仍是受控的内部调用，不是第二个完整主 Agent。它们继续使用现有工具、权限、上下文及事件服务；保留它们是为了避免每次修复或摘要都递归启动完整验收。

## 工厂与宿主接入

```python
from zeekagent import create_zeek_agent
from zeekagent.modules.agent.api.agent_execution import prepare_agent_execution
from zeekagent.modules.agent.api.agent_runtime import ZeekRuntime

# Existing host services have admitted the Run and opened invocation-scoped resources.
execution = prepare_agent_execution(
    model, run, configuration, journal, observer, assembler, middleware,
    intent_stage=intent_stage,
    verification_stage=verification_stage,
    task_coordinator=tasks,
)
runtime = ZeekRuntime()
admitted = await runtime.admit(execution)
agent = create_zeek_agent(
    definition=configuration.agent_binding,
    runtime=runtime,
    checkpointer=managed_saver,
    store=managed_store,
)
try:
    result = await agent.ainvoke(
        admitted.input, admitted.config, context=admitted.context,
    )
finally:
    runtime.release(admitted)
```

上例中的模型、Run、Journal、工具和检查服务由宿主准备，必须处在各自有效的资源生命周期内。`admit` 是宿主 API，不接受模型提交的权限票据，也不会创建用户同意记录。启用完整执行策略时，如果宿主遗漏必需的任务协调或验证服务，装配阶段会明确拒绝，不能静默跳过验收。真实文件/命令/恢复场景使用现有受管理数据库、Saver 和 Store；不需要桌面 UI 或 HTTP 服务，但不能省略这些实际后端。

没有历史适配器或冻结输入时，宿主可向 `runtime.admit(execution, task=...)` 提供任务文本。会话优先从已保存用户输入组装上下文；workflow 优先使用节点冻结输入，避免混入父会话或兄弟节点的消息。构图本身不调用模型、不启动任务、不创建数据库。

`admitted.input` 包含服务给出的 Run、Invocation、代次和配置摘要引用，使第一个检查点也能归属和保留；它们不是权限票据，篡改后不能通过准入。嵌套模型图显式继承宿主的原生执行配置，避免被框架默认步数上限覆盖。

同一个编译图可以被不同准入上下文并发调用。定义摘要、准入实例、Run 代次和当前状态必须匹配；任意输入字典、metadata 或模型输出都不能代替准入。宿主负责在结束后释放准入；workflow 只保留活动节点的运行适配器，完成的模型投影已经结算后立即释放。

公共结果包括 `status`、`data`、`summary`、`artifacts`、`verification`、`limitations` 和 `execution_ref`，不会默认返回全部消息历史或内部连接。正常交付返回完成状态；有界补验后仍缺少必需证据时直接返回 `completed_with_limits` 和 `verification.status=incomplete`，简短说明限制，不再询问是否结束。该结果不等于质量门禁通过，workflow 不能将其当成完整验收成功。用户主动结束仍明确保留未完成状态。审批、提问和后台任务等待继续使用原生 interrupt；运行失败与取消沿原异常和宿主状态通道传播，不能伪装成普通成功结果。

## 同一个完整流程

```mermaid
flowchart TD
    A[宿主准入与检查点] --> B[上下文与必要约束解析]
    B --> C[主 Agent 自主实现]
    C --> D[动态任务和候选结果]
    D --> C
    C --> E[结算本作用域任务]
    E -->|仍需决策| C
    E -->|等待后台结果| W[原生中断与事件唤醒]
    W --> E
    E --> F[选择检查并核对已有证据]
    F -->|需要修复或重设计| G[主 Agent 调整策略]
    G --> F
    F -->|需要真实决定| Q[保存问题与进度]
    Q --> F
    F --> H[本作用域交付授权]
    H --> I[复用已有答复或必要的最终表达]
    I --> J[公共结果]
```

没有为了创建角色、路由、翻译或润色增加独立模型调用。没有恢复 Token 配额或整项运行时限。原有单次调用超时、有界修复/重试和无进展保护继续有效。

## 动态角色与读取范围

主 Agent 继续调用 `start_agent_task`，可在合同中填写 `role_brief`、`requested_capabilities`、`read_paths`、精确 `writable_paths`、依赖及验收要求。

- 角色说明作为任务数据传给工作 Agent，不替换治理提示，不创建全局角色，也不授予工具。
- 明确请求但未获准的能力返回 `task_capability_denied` 与差异；不静默创建缺少必需能力的任务。
- `read_paths` 省略或 `null` 表示继承已准入视图；空数组表示没有项目文件读取；显式值使用规范化 `file` / `subtree`。
- 读范围落实到私有快照的物理内容、目录、搜索和文件读取入口。显式写路径必须落在显式读取范围中。
- 写入仍要求当前任务、精确归属、执行 epoch、工作租约、用户约束和受控发布。输入范围不会因为恢复或角色描述而扩大。

显式读取范围也必须包含尚未创建的归属文件，例如 `read_paths=[{"kind":"file","path":"game/storage.js"}]` 配合 `writable_paths=["game/storage.js"]`。`read_paths=[]` 不能用于需要写文件的任务；校验反馈列出缺失的精确文件，不自动扩大范围。

原候选目录和生命周期、文件 CAS、操作回执、只读验证沙箱均继续使用，没有增加第二套临时目录管理或任务数据库。

普通会话新建或恢复只读任务时，以主 Agent 的稳定视图冻结输入：包含主 Agent 已记录的改动和已接收、已结算的子任务文件，排除未完成及未接收的兄弟任务版本。复用命令隔离的快照组合与内容版本校验；已接收文件遭到外部修改时拒绝准入，不静默纳入。读取范围、工具能力、写归属不随输入刷新扩大。实现任务仍使用其依赖基线；服务托管验证的显式快照、workflow 节点输入均保持原规则。

阶段观测继续使用原阶段身份和 `zeek.phase-timing/1`，以本运行、本代次的已保存状态事件剔除暂停、取消后离线、等待输入等非活动区间。`wall_ms` 表示活动区间并集，`span_ms` 保留起止的自然时间跨度，`suspended_ms` 记录被剔除的时间；模型与工具区间也按相同活动窗口裁剪。此统计不增加模型调用、不改变运行策略，不回写既有已完成阶段的历史观测。供应商 SDK 的未分类异常保留白名单 HTTP 状态及已识别参数原因，仍不透出原始响应正文、提示词或密钥。

开发交付可以保留失败后修复的测试历史，但历史失败不作为通过证据。只有同一任务、相同检查命令、工作目录、输入范围、捕获策略及环境的后续成功运行，才可能替代较早的已知失败；服务还核对成功回执对应当前候选字节和环境。历史记录保存 `superseded_by`，有效 `process_evidence` 只含通过证据。其他检查失败、后续失败、并行旧检查、结果未知、候选变化均继续阻塞；恢复中的旧 epoch 成功回执仍须经过原有保留证据校验。

## Workflow 节点写范围和并行

Agent 节点可声明 `write_scope`，复用任务约束中的文件/子树允许项、`create` / `write` / `delete` 和排除项。没有声明时节点保持只读。声明不覆盖父 Agent、workflow 祖先、会话实时权限、用户任务约束或原文件归属。

节点开始时保留稳定输入快照 ID，存入原 Invocation 的 `input_snapshot_id`。工作流根首次冻结输入，后续节点从已验收快照头取输入，不重新扫描兄弟节点正在写入的实时目录。自己的成功落盘和明确接收的子任务交付进入节点视图。

只有节点通过交付门禁后才冻结 `output_snapshot_id`；节点成功结算后，其相对原输入的差异以内容版本比较合入工作流快照头。合入和 `output_integrated` 确认在同一事务中保存，不再次写项目文件。恢复重复进入已完成节点时直接复用原结果；如果节点完成后、合入确认前中断，则继续尚未确认的合入。快照冲突保留原版本并返回明确错误，不能覆盖已接受的另一版本。

范围占用复用开发文件预留。重叠节点在原节点及其后代尚活跃、或存在未知副作用时拒绝抢占，并返回具体 Invocation。非重叠范围可以并行。目录占用采用保守范围，排除项不会让两个活动节点自动共享同一目录；需要更高并行度时声明更小的范围。范围结算不删除子任务的历史精确文件归属。

节点只能查询、等待、回复、取消和扩展自己创建的任务；新增写路径仍核对节点范围。没有创建第二个调度器；根会话、workflow 节点及验证工作共用原有后台任务服务。

完整节点不占用工作 Agent 执行槽等待自己的验证者。模型请求仍受原模型并发调度控制，工作任务仍受共享子任务容量控制。这避免容量为 1 时“父节点占着槽等待孩子”的死锁。

未经资源约束的宿主命令和外部 MCP 副作用没有因为本次改造而获得新的节点写权；未实现的受控效果类别继续拒绝。workflow 的显式子图、分支、循环和错误策略保持原合同。

## 质量、阶段与恢复

节点使用通用任务协调和同一完整验收流程；开发根级 `module_pipeline` 的全局配置工具不对子节点开放，避免节点改写整个开发任务的模块归属。子节点不能借用根模块结论满足自身义务。

节点复用同一 `VerificationStage`，依据实际变化、检查定义、输入/环境摘要及回执选择检查。不会拿兄弟节点或根模块的“通过”结论替代本节点义务。检查调用、修复和提问身份包含执行作用域。

`Invocation.phases` 保存节点阶段和验证证据；根 Run 的阶段不会被节点覆盖。模型/工具时间按当前 Invocation 及其后代统计；并行时间不直接累加成总耗时。最终交付授权绑定 Run、代次、配置和作用域，节点只能结束自己，不能授权根会话最终交付。

workflow 在编译时挂载可发现的完整 Agent 图，通过原生父 checkpointer 继承执行状态。节点循环沿原有逻辑 Invocation 身份区分新迭代；同一迭代恢复仍使用原操作与输入快照。后台任务等待走同一个事件唤醒机制；回答问题后回到原节点。已经完成的操作和结构化结果复用原回执，未知结果先核对。动态内部模型图的消息恢复只读取同一 Invocation 在各原生命名空间中的最新检查点，补齐原工具所有权而不重新创建工具调用。节点已通过门禁的答复保存到自己的轨迹，不作为整场会话的完成消息。

## 版本与数据边界

数据库维护遵循[存储与恢复](storage-and-recovery.md)。完整图身份由源码定义，不保留不兼容旧图或旧数据库的执行入口。公开 API 版本和字段以[机器契约](../../reference/api/openapi/openapi.json)为准。正常客户端不依赖独立 profile；初始化或恢复属于明确维护操作，不由调用工厂自动触发。

当前验证方法见[验收要求](../../verification/README.md)，历史实现证据见[工厂验收记录](../../archive/verification/core-service/create-zeek-agent-2026-10-20.md)。

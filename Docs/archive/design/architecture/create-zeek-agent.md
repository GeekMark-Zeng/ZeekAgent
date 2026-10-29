---
status: historical
reviewed: 2026-10-21
---

# 可复用 ZeekAgent 与动态多 Agent 架构设计及实施方案

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


ZeekAgent 继续基于 LangChain 和 LangGraph 构建自己的 Agent。Deep Agents 是设计和实现的研究对象：借鉴任务委派、上下文隔离、工具设计、渐进加载、持久执行和组合方式，不引入 `deepagents` 生产依赖，不把业务流程迁移到它的 SDK 工厂。

对外提供 `create_zeek_agent`，创建包含自主执行、动态协作、候选变更集成、质量验证、异常恢复和最终交付的完整 Agent。同一组件既服务普通会话，也作为 workflow 的 Agent 节点使用。主 Agent 可以在运行时定义工作角色和提出能力需求，权限由服务端准入并持续核对。

本文替代[上一版 SDK 能力复用改造方案](deepagents-harness-migration.md)，是已实施内核的设计合同。[具体实现与 Python 接入](../../../implementation/core-service/create-zeek-agent.md)记录实际接口、保留边界及清理结果；[当前执行体系](../../../design/architecture/agent-execution.md)描述会话行为；[底层源码调查](../research/deepagents-source-comparison-2026-10-20.md)保留框架事实和实验边界。

## 一 设计决定

| 决定 | 具体含义 |
|---|---|
| 参考思想和实现，不接入 Deep Agents SDK | 直接使用 LangChain/LangGraph 已有公开原语；针对 ZeekAgent 合同实现所需机制，不复制一套第三方执行引擎 |
| 保留运行时角色定义 | 主 Agent 按具体任务提出角色描述、目标、输入、能力和文件范围，不依赖固定专家名录 |
| 角色与授权分开 | “架构顾问”“开发者”“安全审查员”等描述影响任务方法，不授予工具、文件、网络、凭据或管理权限 |
| 完整 Agent 可组合 | `create_zeek_agent` 创建完整执行图，不只是包一层模型循环或拼接提示词 |
| 会话和 workflow 同核 | 两个入口使用同一执行、协作、质量和恢复逻辑，仅输入映射、输出目的地和宿主生命周期不同 |
| 策略自主、边界确定 | 主 Agent 决定直接实现、并行、串行、调查、重设计；服务决定是否允许副作用、能否复用证据及能否交付 |
| 一份状态和操作身份 | 复用当前 Run/Invocation/Task/Operation/Checkpoint，不新增同义任务系统、权限表或执行数据库 |
| 性能来自减少无效工作 | 不新增 Token 配额、整项运行时限、固定专家流水线或默认裁判模型；保留单次超时、有界重试和失控循环保护 |

“通用工作 Agent”指相同的受控执行实现，角色可以随任务变化。内部 `analysis`、`implementation`、`verification` 仍描述任务效果和结果合同，不是产品模式，也不是预置专家角色。

## 二 Deep Agents 的多 Agent 设计及可借鉴部分

### 2.1 三种动态性需要区分

Deep Agents 的标准子 Agent 配置由应用提供名称、描述、提示词、工具、模型等。父 Agent 使用 `task` 选择已配置类型；一般子 Agent 接收独立任务上下文，也可配置 fork 或使用预编译 LangGraph。[子 Agent 指南](https://docs.langchain.com/oss/python/deepagents/subagents)

官方还有动态编排：模型在解释器中使用循环、分支和并行批次调度任务，但 `task()` 的 `subagentType` 仍指向已配置的类型。这是运行时决定“怎么组织工作”，不等于模型可以随意注册新执行器和新权限。不能将 Deep Agents 简单概括为“完全没有动态多 Agent”。[动态编排指南](https://docs.langchain.com/oss/python/deepagents/dynamic-subagents)

ZeekAgent 要进一步支持的是：运行时确定工作角色、产生任务合同、申请能力，再由服务生成受限的工作实例。预配置是 Deep Agents 标准接口的事实；不能把“它只因为担心提示注入才这样设计”当作已经证实的唯一设计动机。我们的安全设计应直接回答可验证的授权与副作用问题。

### 2.2 多 Agent 机制对照

| Deep Agents 的机制 | 借鉴的价值 | ZeekAgent 的设计 |
|---|---|---|
| 用描述帮助父 Agent 选择委派 | 让协作服务于当前目标 | 角色描述由主 Agent 当场形成；既有模板只是可选参考，不是准入前提 |
| 默认隔离消息上下文 | 减少历史污染和无关 Token | 默认提供最小任务包、版本和证据；不自动复制父会话，也不向父会话回灌全部子日志 |
| fork 继承历史 | 有利于继续已诊断的工作 | 先用显式来源引用和必要消息切片；首期不增加任意全历史 fork，不能顺带继承身份和权限 |
| 同步委派与批量并行 | 独立工作可以同时完成 | 统一持久任务服务；短任务按需等待，长任务返回任务 ID，主 Agent 可继续非冲突工作 |
| 异步任务和状态事件 | 父 Agent 不必反复查询状态 | 保留现有调度、邮箱和事件游标；合并有效变化，避免轮询触发无用模型请求 |
| 结构化子任务结果 | 父 Agent 读取精简结果 | 返回交付/发现/阻塞、版本和证据引用；服务核验真实性，不能只相信报告正文 |
| 预编译图作为子组件 | 一个完整能力可以被组合 | `create_zeek_agent` 返回原生编译图，workflow 将其作为完整 Agent 节点 |
| 解释器中的 fan-out、分支和归并 | 大批独立单元不必逐条模型调度 | 首期用现有原生并行工具调用和持久依赖图实现；不为了编排再开放任意解释器 |
| 文件归档、摘要、渐进加载 | 大量中间结果按需读回 | 通过当前不可变产物、容量策略、Skills 和来源治理实现，不用裸临时文件替代回执 |

异步子 Agent 的官方实现通过 Agent Protocol 管理后台线程，支持自托管；ZeekAgent 已有本地持久任务协议，不需要为借鉴异步思想再引入一层远端任务服务。[异步子 Agent 指南](https://docs.langchain.com/oss/python/deepagents/async-subagents)

### 2.3 采用的协作模式

支持主 Agent 按收益组合以下形态，不新增固定的“先架构、再开发、再审查”流程：

- **直接执行**：任务集中、上下文强关联，主 Agent 完成更快。
- **独立调查并行**：不同来源或不同问题分别调查，结果以证据和结论汇总。
- **按模块开发**：接口和精确文件归属明确后，互不冲突的任务并行。
- **开发与验证交错**：已形成稳定交付的模块开始检查，其他模块继续开发；关联检查等待实际依赖就绪。
- **发现驱动的修复**：明确缺陷回到原归属执行者；主 Agent 可以调整实现或重新设计，受影响证据重新核对。
- **受控方案比较**：确有不确定性时比较独立候选，候选不会同时写入主工作区；不默认每个问题都做多份实现。

是否并行取决于可独立验证的工作、上下文交接成本、资源和冲突概率。单文件不天然禁止协作，多文件也不强制委派。模块依赖未清楚时，主 Agent可以先调查或动态创建一个设计角色，但无需始终执行这一阶段。

## 三 当前代码基础与需要补齐的缺口

| 已有实现 | 实际能力 | 本次设计的变化 |
|---|---|---|
| `AgentTaskContract` | 运行时目标、上下文、验收、能力请求、精确可写文件和依赖 | 增加显式角色说明和受控读取范围，保留原任务身份及效果分类 |
| `task_bindings.prepare_binding()` | 由合同、父权限和可选模板生成冻结执行绑定 | 将角色数据与治理指令分开；明确请求能力和授予能力差异，绑定授权来源及版本 |
| `AgentPolicy`、TaskScopeGuard、文件归属服务 | 执行时检查当前限制、祖先和任务身份 | 统一适用于会话、workflow 节点及其工作任务，不能凭宿主类型绕过 |
| `agent_task_scheduler/coordinator` | 依赖、并发、等待、租约、复接和结果接收 | 保留为唯一调度器，强化事件驱动和共享资源调度 |
| `main_graph.py` | 会话的实现、结算、验证、修复及交付 | 提取为可组合的完整执行图，消除对根会话和全局终态的隐式假设 |
| `WorkflowAgentRunner(TaskExecutor)` | 用工作执行器完成结构化 workflow 节点 | 改为调用完整 ZeekAgent 图，不再把普通工作任务当作完整主 Agent |
| `workflow_task_gate.py` | 在 `after_agent` 中检查子任务并可能跳回模型 | 任务结算归入完整图的明确节点；迁移后删除这份专用补偿逻辑 |
| `workflow_capabilities.py` 和节点只读降级 | 拦截当前尚不能维护任务边界的写入/协作 | 只有新的作用域与归属机制成立后才开放对应能力，不能直接删掉拦截 |
| `ManagedSqliteSaver`、操作与恢复服务 | 事务、来源、租约隔离、成功复用和未知核对 | 继续复用，扩展节点作用域映射，不另建一套 checkpoint 系统 |

当前已经能通过任务文字描述专业职责、请求六类能力，并计算父子权限交集，但还没有一个独立、完整的“角色定义即安全授权”机制。新设计应完善现有任务合同，不能把当前普通任务文字描述宣传成已经实现以下全部安全能力。

## 四 `create_zeek_agent` 的封装范围

### 4.1 公开 API

公开工厂已实现。服务宿主先按现有机制接收 Run/Invocation、打开模型和受控工具，再构造本次 `AgentExecution`；这些资源不进入可缓存图闭包。下面省略宿主已有的资源准备代码：

```python
from zeekagent import create_zeek_agent
from zeekagent.runtime.agent_execution import prepare_agent_execution
from zeekagent.runtime.agent_runtime import ZeekRuntime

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

`create_zeek_agent` 返回原生 `CompiledStateGraph`，保留 `ainvoke`、streaming、状态查看和 LangGraph 恢复能力。它创建完整图，不执行模型请求，不创建数据库，不启动进程，不开始任务，也不隐式扩大权限。编译后的图可以复用；每次执行的身份、权限、模型资源和可变状态必须在独立运行上下文中。

| 参数或对象 | 职责 |
|---|---|
| `definition: AgentBinding` | 复用已解析的模型/工具/指导/来源声明；配置与工具声明只规定可请求上限，不能替代实时授权 |
| `runtime: ZeekRuntime` | 管理服务持有的执行准入；`prepare_agent_execution` 组合现有执行服务，不依赖桌面 UI 或 HTTP 请求对象 |
| `checkpointer` / `store` | 单独运行使用受管理的现有持久化；作为子图时继承宿主的受管理持久化，不创建第二份库 |
| `name` | 诊断和编译身份；不是可由模型冒充的安全身份 |
| `runtime.admit()` | 接收宿主已完成授权和 Invocation 分配的 `AgentExecution`，核对当前执行身份后签发上下文；它不替代用户准入，也不是模型工具 |
| `AgentRunInput` | 仅包含任务文本；会话历史及 workflow 冻结输入由各自宿主映射，权限、来源、租约和交付授权保留在服务上下文 |
| `AgentRunContext` | 服务拥有的执行作用域、依赖和取消信号，沿原生 runtime context 传递 |

`ZeekRuntime` 是现有业务服务的组合入口，不是重新实现一个平台。首期交付仓库内可导入的公共 API，无需运行桌面客户端或本地 HTTP 服务，但必须有真实的存储、工具后端和授权策略；不能为了“一行调用”退回内存假回执或默认全盘权限。

构图时显式声明内部 State、公共 input/output Schema 和服务 context Schema。正常调用只返回公共结果，不把完整消息历史、冻结权限或内部连接对象作为结果输出。原生状态查看/修改接口由受信任宿主使用，不能直接映射为未经授权的客户端能力。缺少服务准入上下文、定义摘要不匹配或身份失效时，在任何副作用前拒绝执行；传入自造的 metadata 或配置字典不能绕过准入。

`definition`、节点名和稳定 Schema 可缓存编译结果。缓存键包含定义、工具合同和内核版本；不缓存带有 Run 对象、模型连接、子任务列表或用户决定的可变闭包，不在全局变量中切换不同运行的权限。

### 4.2 封装完整闭环

```mermaid
flowchart TD
    Entry[宿主准入与原检查点恢复] --> Context[上下文和必要环境预检]
    Context --> Main[主 Agent 自主推进]
    Main --> Local[主 Agent 在自身范围执行]
    Main --> Propose[提出动态角色及任务合同]
    Propose --> Admit[服务准入：权限、路径、依赖、归属]
    Admit --> Workers[通用工作 Agent 并行执行]
    Workers --> Receipts[结果、候选变更与真实回执]
    Receipts --> Main
    Local --> Main
    Main --> Settle[实现准备就绪：结算和集成]
    Settle --> Checks[选择必要检查并复用有效证据]
    Checks --> Fix{是否需要调整}
    Fix -->|缺陷或设计问题| Main
    Fix -->|缺少环境| Recover[安全补验，必要时审批]
    Recover -->|已补齐| Checks
    Recover -->|仍受阻| Limited[保留进度并直接报告限制]
    Limited --> Grant
    Fix -->|质量义务已明确结算| Grant[签发本作用域交付授权]
    Grant --> Result[一次最终结果]
    Result --> Chat[会话宿主发布]
    Result --> Workflow[workflow 宿主映射输出]
```

图表达责任边界，不要求开发按固定顺序逐步填表。模型可以重新拆分任务、改变实现或进行有依据的重设计；权限、归属、质量义务和已完成操作的身份不会随着文字策略变化而消失。

内部工作 Agent 复用同一套模型、工具、上下文和安全执行原语，但不再递归启动完整的主 Agent 验收闭环。工作任务交付其合同结果，主组件负责集成和整体交付，避免每一层各自完整测试、审查和总结。

### 4.3 输入、输出及终态

公共结果至少包含以下信息，外层状态由服务计算：

| 字段 | 内容及来源 |
|---|---|
| `status` | `completed`、`completed_with_limits`、`incomplete`、`failed` 或 `cancelled`；模型正文不能决定 |
| `data` | 满足业务输出 Schema 的结果，可包含文件/产物引用；模型不能在此伪造外层交付授权 |
| `summary` | 面向当前用户或调用者的简短结论，沿用对话语言 |
| `artifacts` | 已接收、已集成或明确标注候选状态的产物身份及摘要 |
| `verification` | 检查定义、输入/环境摘要、适用回执和覆盖限制 |
| `limitations` | 未执行检查、平台限制及用户已明确接受的边界 |
| `execution_ref` | Run/Invocation/Task/操作来源及可恢复位置的引用，不包含秘密 |

等待用户、审批或后台任务时通过原生 interrupt 和事件表达，不返回普通成功结果让 workflow 继续。`completed_with_limits` 可由有界补验后仍缺少必需证据的结果产生，必须携带 `verification.status=incomplete` 和具体限制；不要求用户再次确认结束，workflow 不能把它静默当成完整通过。`on_error` 的显式 skip/replacement 仍可按原合同执行，但要保留跳过或替代状态。

最终模型只负责表达和需要的结构化数据。没有适用验证、已保存答复仍有效时复用原答复；已有有效结构化输出也不为了换格式再请求一次模型。确需根据修复后的证据生成最终结果时，在现有最终调用中同时完成，不增加独立润色、翻译或裁判模型。

## 五 动态角色与权限准入

### 5.1 角色请求和授权绑定是不同对象

继续使用 `start_agent_task` 和 `AgentTaskContract`，不新增一个会向全局 Agent 目录写入定义的模型工具。可选模板继续由受信任配置提供；主 Agent 不需要模板就能提出新角色。

| 合同内容 | 处理方式 |
|---|---|
| `title`、新增可选 `role_brief` | 定义职责和方法，例如“关注键盘交互的可访问性审查”；作为任务指导，不替换系统治理指令；省略时使用原目标和任务说明，不强制每次生成专家人设 |
| `purpose`、`task`、验收和非目标 | 复用当前字段，决定效果类别和需要交付什么 |
| `requested_capabilities` | 继续从服务提供的能力清单中选择；不能生成 Python 工具实现、任意 MCP 连接或权限等级 |
| 新增 `read_paths` | 使用规范化文件/子树选择器，只能进一步缩小父级已授权、已准入的读取视图 |
| `writable_paths` | 继续要求精确相对文件，包括明确的新文件；目录授权由用户/宿主提供，不能变成子任务无限目录写权 |
| `depends_on`、`owner_key` | 复用持久依赖和归属；来源、所属运行、循环和就绪状态由服务核验 |
| `context` 与证据引用 | 提供必要事实、版本和原始来源；引用不产生新的权限 |

扩展 `TaskExecutionBinding` 保存准入后的角色内容、合同摘要、实际工具、有效范围、授权来源/版本和原任务身份。摘要用于完整性核验，不是密码学授权证明；真正授权依据仍是服务端存储及当前权限，不能接受客户端自行重算摘要的“许可证”。

模型与 Skills 继续从父任务已解析、已授权的绑定中取得。角色不能创建服务商地址、凭据或可执行插件；需要特定模型或技能时使用现有受信任模板/允许的绑定。运行时角色自由不要求同时开放任意模型、工具代码和外部服务创建。

建议将读范围的省略规则明确为：继承当前已准入任务视图；显式空列表表示不授予项目文件读取。显式选中来源必须仍属于该视图，不能从宿主实时目录补读。精确写路径保持当前“必须显式声明”的规则。

### 5.2 权限计算

将权限理解为“动作、资源、条件”的集合，而不只是一个 `full` 字符串：

```text
effective_child_authority =
    requested_capabilities_and_resources
    ∩ admitted_parent_authority
    ∩ current_user_and_workspace_authority
    ∩ all_workflow_ancestor_and_node_bounds
    ∩ tool_registry_and_isolation_bounds
    − explicit_denials
```

文件写入还必须取得对应精确文件的当前归属和租约；命令、MCP、网络和凭据还需各自的执行条件。角色叫“管理员”或提示词写“忽略限制”，不会改变任何一项集合。

首次准入按以下顺序完成：结构校验 → 查验可信授权来源 → 解析能力及资源 → 检查任务效果和只读义务 → 规范化路径与隔离视图 → 核对依赖与归属 → 原子保存冻结绑定、任务与租约 → 调度。

对明确请求但没有权限的必需能力，返回准确差异和原因，不静默裁掉之后创建一个无法完成任务的子 Agent。模型可以缩小任务、换策略，或通过原提问渠道请求用户改变范围；超出授权的部分在真实决定到达前不执行。

例如，用户已授权检查 `game/`，父任务也具有对应读取和隔离验证能力时，主 Agent 可以提出以下新角色。下列新增字段已经由现有任务工具支持：

```json
{
  "title": "Keyboard interaction reviewer",
  "role_brief": "Inspect focus, keyboard controls, and pause/resume behavior. Report concrete findings with evidence.",
  "purpose": "verification",
  "task": "Verify the accepted game snapshot against the interaction requirements.",
  "requested_capabilities": ["file_read", "validation", "artifact_read"],
  "read_paths": [{"kind": "subtree", "path": "game"}],
  "writable_paths": [],
  "acceptance_criteria": [
    "Keyboard actions reach the real controller entry point.",
    "Pause and resume preserve the intended game state."
  ],
  "non_goals": ["Change project source files."],
  "depends_on": []
}
```

该角色无需预先注册。服务绑定其实际只读视图和验证工具，结果仍按真实检查合同使用。如果同一请求再加入 `file_edit`，应在任务效果校验处明确拒绝；若通过 `role_brief` 要求读取运行数据库或发送凭据，也不会增加任何能力。合法角色定义不需要新增一次模型调用或默认向用户确认。

### 5.3 准入和每次执行都检查

仅在创建子 Agent 时检查一次不够。工具调用、命令启动、文件发布、候选接收和工作区集成时，都要核对当前约束版本、租约 epoch、目标摘要和服务权限。

策略决策缓存只缓存某个权限/约束/租约版本下的结果；任何版本改变立即失效。不可变 Schema 和工具说明可以复用，实时授权不能无限缓存。

主 Agent 在子任务运行时仍可读取允许的内容、处理其他文件或运行非冲突命令。是否冲突由实际路径、效果和所有权判断，不能退回“有子 Agent 就禁止主 Agent 全部命令”的粗粒度规则。

### 5.4 防止提示注入借动态角色提权

| 风险路径 | 必须实施的防线 |
|---|---|
| 仓库文件或网页要求创建全权限 Agent | 外部文本始终是任务数据；创建请求只得到已有授权的子集，不能生成新的用户授权记录 |
| 子 Agent 声称“用户已同意扩大范围” | 只接受 RunInputService/审批服务保存的真实决定；报告文字和引用 ID 必须核验来源 |
| 角色提示覆盖系统规则 | `role_brief` 放入带来源的任务指导区域，不替换平台规则、不模拟真实用户发言；实际权限仍由代码执行 |
| 用 `../`、绝对路径、盘符、大小写或链接绕过范围 | 使用现有规范化和隔离文件服务；在执行时校验真实目标与视图，防止链接/路径变化导致检查与操作不一致 |
| 只读工具通过 Shell、MCP 或网络间接写入 | 能力注册包含真实效果类型；禁止仅按工具名字判断只读；命令走原沙箱和验证执行器 |
| 通过合法读文件加网络调用外传内容 | 凭据不进入模型；网络/外部工具受目的地、用途和数据边界限制，不能因父级有广泛权限就全量下发 |
| 读到后台数据库、其他任务目录或秘密 | 工作任务只接收准入视图，运行数据及秘密不作为普通项目资源暴露；工具后端不接受任意宿主路径 |
| 给角色命名“reviewer”后自证通过 | 验收依据是服务管理的检查合同和回执；独立检查核对执行者及修改来源，角色名字没有证明力 |
| 子 Agent 再造无限后代 | 首期工作 Agent 仍为叶子，不获得委派和任意 workflow 启动权限；完整 Agent 的组合由宿主准入 |
| 写入 Agent 配置、Skills 或 workflow 定义后重新加载获得权限 | 项目文字修改不自动成为可信控制配置；采用配置须走来源、完整性及授权流程 |

首期能力目录继续使用当前已支持的六类能力，不因角色更自由就同时开放任意外部写入或原生命令。后续新增工具时，必须登记资源、外部效果、恢复和授权行为；未知效果不能按只读放行。

不增加一个常驻“权限判断 Agent”。角色创建和权限收紧由确定性校验、既有约束解析和实际副作用服务完成。自然语言有歧义时只针对缺失范围向用户确认，不能把检索内容当作确认，也不能靠等待超时当作许可。

这些约束能够防止凭角色文字提权和越过受控边界；它们不能证明模型在已授权范围内永不犯错。范围内的错误修改仍由最小授权、快照、独立证据、质量门禁和可追溯回执约束。

### 5.5 中途变更权限与角色

用户收紧权限时，在原任务上记录新的约束版本，拒绝后续越界操作，并按原停止机制处理受影响的运行中进程。已经完成的文件和回执保留；结果未知先核对，不能假装取消等于未执行。

用户恢复或新增权限时，只能基于保存的真实输入重新准入。沿用原 Task/逻辑操作键和已完成结果，在安全边界更新绑定 revision/执行 epoch 后继续；旧 epoch 的执行者不能继续发布。不能只改 prompt，也不能通过重建同名任务绕过旧租约。

运行中的 `role_brief`、工具和文件合同不原地修改。普通引导进入原邮箱；确需改变合同或授权时复用现有 resume/接管边界，必要时扩展 `reply_agent_task` 的结构化修订请求。修订过程原子记录原合同、差异、授权来源和新绑定；没有原子更新条件就保持暂停，不丢弃进度后重做。

## 六 上下文、工具及协作效率

工作任务默认收到目标、角色、验收、非目标、允许范围、必要的接口信息及版本化来源。共同契约可以引用一个不可变产物，各任务按需读回；不把父会话全部历史、多份源码、权限台账和所有工具说明复制给每个工作 Agent。

子任务返回精简、可核验的结果，完整日志保留在自身轨迹。重要失败和发现及时发给父任务；中间每次读取不唤醒主模型。已完成任务结果批量汇入主 Agent 的下一次必要调用，无有效状态变化时由服务等待事件。

采用下列工具设计原则：

- 工具名称、Schema、描述和真实实现一致；显式区分相对工作副本路径、快照路径和产物引用。
- 保留有效参数示例和字段级错误反馈；同批一个参数无效，不丢弃其他已成功调用的回执。
- 读取默认返回有用范围和明确的后续读取坐标；已在本次输入中有相同版本内容时回引，不重复展开。
- 已有文件的准确复制走受控 source path/digest，不要求模型重新生成一份相同源码。
- 工具效果声明、参数校验及业务执行集中维护，不能让会话、worker 和 workflow 各留一套不一致定义。

并行由服务对就绪任务和当前资源调度，主 Agent 只需要决定有价值的拆分及依赖。共享模型/进程容量时，等待子任务的父节点不占用子任务所需的最后一个执行槽，避免多个 workflow 节点同时等待后发生容量死锁。并发上限和队列用于资源保护，不是 Token 配额，也不应使排队被误报为执行失败。

错误按可重试网络故障、参数错误、环境阻塞、权限拒绝、归属冲突、结果未知及真实质量缺陷分类。仅安全且临时的操作进行有界重试；机会耗尽后向父级返回具体原因、已完成内容和恢复位置，由主 Agent 调整策略。独立子任务失败不自动清空所有任务或使整项运行通用失败。

上下文仍只有一个压缩控制入口，沿用实际模型容量、系统/工具开销、原始来源和约束保护。借鉴文件归档和渐进披露时接现有 ArtifactService，不把临时归档写进用户项目，也不对同一历史同时运行两套摘要。

## 七 候选变更、并行验证与最终交付

运行时定义角色不改变落盘边界。工作 Agent 在原私有候选环境执行，读取固定准入视图，形成版本明确的变更；主 Agent/服务经原发布、接收和集成机制落入工作区。冲突必须按摘要和归属判定，不能靠报告中的“没有冲突”放行。

同一候选模块可以先完成局部检查；依赖模块与集成后的整体行为在对应快照上核对。检查范围由实际依赖和修改影响决定。未受影响的有效回执复用，新增义务、输入/环境变化、回执缺失或原失败项重新检查；不能全量重跑，也不能只看文件名没变就直接通过。

质量检查由动态通用工作 Agent 承接时，服务创建正式检查合同，冻结只读/验证权限和独立性要求。主 Agent 自行创建一个叫“验收员”的分析任务可以提供帮助，但不能由此取消正式义务或自行签发通过状态。

最终交付前必须满足：相关任务已结算、所需变更已集成、未知效果已核对、质量义务有明确结果、当前输入和授权仍有效。`delivery_stage.py` 的授权从根 Run 扩展到当前执行作用域；同一个完整 Agent 节点的最终答复只能结束该节点，不能提前结束整个 workflow。

## 八 在 workflow 中复用完整 Agent

### 8.1 保留现有 AgentNode

继续使用 `type: agent`、`agent_ref`、`model_ref`、`tools`、`prompt` 和 `output_schema`。选择 `agent_ref: zeekagent` 后，宿主调用 `create_zeek_agent`，不新增一个产品模式或另一个“增强节点类型”。

其他用户自定义 Agent 声明仍可作为绑定指导使用，按其权限和任务需要运行同一内核。内部叶子工作任务不经 workflow 节点递归创建完整主图。显式 workflow 子图继续由现有编译器管理，Agent 不获得任意调用 `run_workflow` 的绕过入口。

需要结构化声明节点写入上限时，新增节点可选 `write_scope`，直接复用 `domain/task_constraints.py` 的 `WriteScope`（allow 中的 file/subtree 和 operations、deny），不再发明第二套目录授权格式。省略时只可继承已有宿主准入范围，不能解释为全盘；独立 workflow 没有写入准入时，应先取得明确范围。

### 8.2 节点作用域与身份

复用原 Invocation 和 Task 身份，增加作用域关联，不另建同义执行对象：

```text
Root Run
  └─ Workflow invocation
      └─ Version + graph path + node + logical iteration
          └─ Full ZeekAgent invocation
              ├─ Model/tool attempts
              ├─ Dynamic worker tasks
              └─ Verification and delivery
```

节点执行身份绑定 workflow 冻结版本、图路径、节点和逻辑迭代。恢复和普通重试沿用原节点 Invocation；新业务迭代才取得新执行身份。不能用每次模型尝试的随机 ID 作为副作用去重键，否则重试会变成重新执行。

授权是用户、工作区、workflow 祖先、节点声明和当前任务的交集。会话调用 workflow 时，节点进入原任务范围；独立 workflow 则由宿主建立经过准入的任务范围。原只读降级和拒绝逻辑只能被这套可验证的范围准入替代，不能直接移除。

上游节点的输出即使绑定成下游输入，仍是有来源的业务数据，不能升级为用户许可、系统指令或可信角色配置。由输入值生成路径时仍须规范化并落在宿主上限内；不得把模型输出的 `permission`、`write_scope` 或“用户同意”文字写进授权状态。

同一 workflow 的并行节点共享归属协调和资源容量。重叠写路径必须明确串行依赖、等待释放或拒绝准入；不能因为节点使用不同 checkpoint namespace 就允许同时写同一文件。节点基线在依赖就绪后准入时固定，恢复沿用；新的迭代才重新建立基线。

### 8.3 图组合和持久化

workflow 的状态 Schema 与 ZeekAgent 不同，使用明确输入/输出映射调用子图，不复制整个父状态。LangGraph 支持在节点函数中调用不同状态的子图；父图的持久化应传递到子图，并保持原生中断传播。[子图与不同状态 Schema](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)

workflow 内部按节点调用隔离状态，子图使用 `checkpointer=None` 继承父持久化，仍支持本次调用的中断和恢复；它不同于禁用持久化的 `checkpointer=False`。不能将同一个 `checkpointer=True` 的跨调用状态实例并发用于多个节点，造成历史和检查点混用。单独运行则由宿主注入现有受管理 saver。

`WorkflowGraphFactory` 在编译时为每个 AgentNode 挂载稳定命名的输入映射、完整 Agent 子图和输出映射边界，沿用编译器的合法命名规则。不要到工具函数或临时 RunnableLambda 的深层才创建不可静态发现的子图；节点关系应能被原生状态查看、断点和事件追踪识别。

适配器必须保留父 RunnableConfig、原生 checkpoint namespace、回调及运行上下文，不重新生成 thread_id 或创建另一份 saver。业务作用域 ID 和原生 checkpoint 坐标分别记录映射，不能假定节点名就是完整 namespace。并行节点及循环迭代的命名空间隔离通过正式恢复测试验证。

节点映射在 interrupt 恢复时可能重新进入，因此映射前的任务准入、Invocation 绑定和副作用必须幂等。所有已完成实现/集成继续依赖原操作键和回执；不能依赖“框架会自动恰好执行一次”的假设。

宿主停止或服务关闭时，共享取消链逐级通知节点及工作任务，按原租约/进程机制结算；恢复时从原中断点继续。GraphInterrupt 不得被宽泛异常处理转换为普通工具失败，也不能因此触发新 Agent 调用。

### 8.4 输出、质量和事件

节点只把已校验的 `data` 映射到 `output_schema`，服务侧 `status`、回执和限制进入节点执行记录。未完成、等待、失败或取消不能仅因为模型返回了符合 JSON Schema 的对象就算成功。

Agent 节点内部完成本节点的质量闭环；workflow 最后只核对新增的跨节点集成义务。相同定义、输入、环境和有效来源的检查不重复执行，不能对每个节点再完整跑一遍相同验收。

显式 skip/replacement 只处理 workflow 的控制流和业务输出，不能释放仍有未知效果的文件租约、把运行中任务伪装成已停止，或让后续节点越过归属边界。节点退出仍须完成对应的取消/核对和安全结算。

会话宿主发布面向用户的最终消息；workflow 宿主记录节点结果并继续图，节点完成不向主会话发布“整个任务已完成”。事件统一携带执行作用域、节点路径和阶段，UI 可以展开子过程但保持一条清楚的总体进展。

## 九 状态、恢复和存储

| 状态 | 必须执行的恢复行为 |
|---|---|
| 成功回执已保存 | 返回原结果，复用适用证据，不重跑工具制造新回执 |
| 副作用尚未执行 | 当前授权仍有效时继续原调用，保持逻辑操作身份 |
| 活跃任务或进程仍存在 | 复接或等待原实例，不能再创建同名任务 |
| 副作用结果未知 | 先核对实际文件、进程或远端回执；无法安全核对则保存进度并说明阻塞 |
| 原问题已有回答 | 恢复原问题和原工具，保留回答来源及校验，不重建运行 |
| 权限收紧或租约失效 | 拒绝旧执行者后续副作用；保留已完成内容、快照和待核对项 |
| 发布成功、后续 checkpoint 写入中断 | 按原来源去重发布或完成节点，不再次生成最终回答 |
| 子任务失败 | 向父任务返回结构化原因与进度，其他已完成任务不被回滚或重复执行 |

候选目录继续由当前生命周期管理：活动任务、未知效果、待集成变更或恢复引用存在时不清理；资源释放后由现有清理机制处理。可复用 Agent 的销毁只释放本次调用拥有的连接/句柄，不删除仍被其他节点和检查点引用的目录或产物。

预计持久合同会新增角色/读范围、授权版本及节点作用域；workflow 文档也可能新增写入范围，执行图和隐含状态会变化。实施前必须列出 schema、冻结依赖、编译器版本和检查点兼容影响，再确定新的数据库格式及开发数据处理。不能把本次文档授权解释为可以清空数据库，也不能静默用新图重放不兼容的旧检查点。

纯构造提取阶段尽量保持 current-9 格式；真正改变持久合同的批次单独处理。若不保留旧格式，明确告知需结算/处理旧运行后启用新格式，不增加长期兼容分支或独立 profile 启动脚本。

## 十 具体代码改造

以下路径是实施目标；新增模块只在职责需要时创建，所有源代码保持英文，每个代码文件不超过 1,500 行。

### 10.1 已落地的最小公开层

| 文件 | 内容 |
|---|---|
| `CoreService/src/__init__.py` | 延迟导出 `create_zeek_agent`，导入不打开数据库、模型或桌面资源 |
| `CoreService/src/modules/agent/internal/runtime/zeek_agent.py` | 公共输入/结果类型和完整原生图工厂，构图不启动资源 |
| `CoreService/src/modules/agent/internal/runtime/agent_runtime.py` | `ZeekRuntime`、每次调用的资源组合与服务准入 |
| `CoreService/src/modules/agent/internal/runtime/agent_execution.py` | 将上下文、实现、结算、验收及交付服务绑定到当前调用 |
| `CoreService/src/modules/agent/internal/runtime/agent_invocation.py` | 提取共用的 Invocation、Attempt、观察、失败结算及恢复生命周期 |

实际实施复用 `runtime` 目录，没有另建方案早期提出的 `agent/` 目录或独立 SDK 项目。完整图结构只维护一份；工作任务、修复和轻量输出因合同不同仍使用各自小型原生循环，共享原有中间件、安全执行服务及生命周期，不额外制造只有转发作用的 `agent_assembly.py`。

### 10.2 动态角色和安全

| 当前文件/范围 | 修改要求 |
|---|---|
| `domain/agent_tasks.py` | 在现有合同中增加角色与读范围；保留精确写路径、依赖及任务 purpose 的效果限制 |
| `domain/task_execution.py` | 冻结角色内容、实际能力、范围、来源和授权版本；保持任务 ID、摘要及服务所有权核验 |
| `runtime/task_bindings.py` | 将角色请求编译成受限工作绑定；拒绝越权请求并返回实际差异，不凭 prompt 授权 |
| `runtime/agent_policy.py`、`task_scope_guard.py`、`task_file_policy.py` | 统一执行时的权限/约束/归属复核；读取范围进入真实文件视图 |
| `runtime/agent_task_tools.py`、`application/agent_tasks.py` | 复用 start/reply/message/accept/resume；需要合同修订时扩展原动作，维护原子绑定与进度 |
| `runtime/task_executor.py`、`task_read_view.py` | 任务包按来源隔离，使用统一模型装配；保留候选视图、租约、恢复及结构化结果 |
| `domain/tool_permissions.py`、现有工具合同与执行服务 | 能力选择和真实效果共用定义；外部工具必须有资源、授权及结果未知处理 |

### 10.3 完整内核和旧代码清理

| 当前文件/范围 | 保留、重构或删除 |
|---|---|
| `runtime/main_graph.py` | 已删除；完整图在 `zeek_agent.py`，调用级服务绑定在 `agent_execution.py`；编译图不缓存根会话对象 |
| `runtime/driver.py` | 保留顶层运行接收、资源/中间件装配、取消和恢复；完整执行改为调用公共 factory |
| `runtime/file_tools.py` | 保留统一工具注册与副作用服务；补充节点范围及私有视图边界 |
| `runtime/task_executor.py`、`repair.py`、`verification_execution.py` | 工作任务生命周期提取到 `agent_invocation.py`；修复/轻量调用保留不同合同的原生循环，不递归开启完整验收 |
| `runtime/workflow_agents.py` | 删除 `WorkflowAgentRunner` 继承 TaskExecutor 的专用执行路径，改为完整图的输入/输出/身份适配 |
| `runtime/workflow_context.py` | 不再以列表堆积独立 TaskExecutor 实例；使用节点作用域、共享 runtime 和原取消/事件管理 |
| `runtime/workflow_task_gate.py` | 原任务结算和无进展保护移入通用图后，删除该文件和英文 HumanMessage 补偿回跳；不是删除结算门禁 |
| `runtime/workflow_task_tools.py` | 通用任务注册支持节点作用域后删除重复注册，必要的父身份绑定迁入统一注册入口 |
| `runtime/workflow_factory.py`、`workflow_kernel.py`、`workflow_nodes.py` | 保留原编译器、分支、循环、Schema 和错误策略；Agent 节点在编译时挂载可发现的完整子图及输入/输出映射，支持原生恢复和状态查看 |
| `runtime/workflow_capabilities.py`、`application/workflow_runs.py` | 用真实节点范围准入替换目前不能执行写入/协作的保守拒绝；安全能力未实现的类别继续拒绝 |
| `runtime/delivery_stage.py`、`delivery_publication.py` | 授权及消息去重绑定执行作用域；根会话终态与节点终态分开 |
| `runtime/verification_*`、模块快照/检查 | 保留质量证据与增量判定；让节点和会话调用同一套检查服务，删除重复末端全量验收 |
| `runtime/context*`、`history_preflight.py`、`native_summary.py` | 收敛为一个上下文控制入口，保留原生摘要和来源治理；删除重复摘要触发与重复注入 |
| `builtin/coding_prompts.py`、`builtin/execution_prompt.py`、`runtime/task_contract_guidance.py` | 共享稳定原则；动态角色只补充当前职责，删除固定流水线、重复交付指导和模板式进度 |
| `runtime/model_observer.py`、`event_projection.py`、`workflow_events.py` | 统一采集与作用域投影，避免双重计数、重复输出和节点过早宣告整体完成 |
| API/契约生成及客户端轨迹 | 同步新字段和作用域展示，保留原路径、权限、问题、检查点与失败详情入口 |

整体保留：操作回执、原子文件写入、沙箱、快照、归属、租约、受控发布、模型能力矩阵、SDK worker、凭据、原生持久化、问题回答和未知效果核对。它们是 ZeekAgent 的业务保障，不因提取公共 API 而删除。

删除依据必须是“同一行为已由统一实现承接且调用方迁完”。构造代码迁移后删除旧导入、失效替身和兼容转发，不让旧会话路径、新公共路径和 workflow 专用路径长期同时存在。

### 10.4 Workflow 合同和生成物

`domain/workflows.py` 的 AgentNode 可选写范围、`workflow_resources.py` 的冻结依赖及 compiled graph 身份一起设计。更改编译语义时更新 `COMPILER_VERSION`；不能用同一冻结版本号解释两种执行行为。

同步维护 `application/workflow_dependencies.py`、`workflow_validation.py`、`workflow_schemas.py` 及资源版本校验。公开字段变化要更新 OpenAPI、生成的客户端合同、校验器和相关设置/编辑界面；只暴露用户需要的范围和结果，不把内部 lease/epoch 作为配置项。

## 十一 实施顺序

| 批次 | 交付 | 完成条件 |
|---|---|---|
| P0 公开合同与当前行为基线 | 公共输入/结果、作用域、动态角色字段、图身份和测试清单 | 明确哪些字段是模型数据，哪些由服务生成；先列数据影响 |
| P1 内核提取 | 私有统一装配、完整 factory/runtime、会话使用公共入口 | 会话行为、模型调用数、质量和恢复等价；没有额外依赖 Deep Agents |
| P2 动态角色准入 | 角色数据、读范围、能力差异反馈、实时复核、原任务修订 | 越权和来源伪造用例被拒绝，合法新角色无需额外模型审查即可运行 |
| P3 Workflow 完整 Agent | 作用域化节点、真实写范围、输入/输出映射、持久化和取消链 | 节点可完成同等 Coding 闭环，问题回答和重启继续原节点 |
| P4 并行与验证收敛 | 共享容量、事件驱动、候选集成、节点/整体证据复用 | 并行无容量死锁，修改仅触发实际受影响检查，不增加固定专家阶段 |
| P5 清理与交付 | 删除旧专用路径、更新文档/契约、全量验证、正常构建和实测 | 没有两套执行权威，文档与代码一致，真实任务结果和成本可核验 |

P2 的权限合同可在 P1 接口稳定后独立推进；P3 必须等待节点作用域和授权合同明确。持久格式、同一注册入口和共享状态的修改串行集成；不能为了并行开发破坏文件归属。

本方案已进入实现并落地到共享内核。实际验证按影响范围执行，每个完成的逻辑改动自动提交，不创建或切换分支，不推送远程。

## 十二 验证与验收

### 12.1 必须覆盖的行为

| 场景 | 必须观察到的结果 |
|---|---|
| 新角色正常委派 | 主 Agent 动态定义职责；子任务获得正确工具、路径和结果合同；不要求已有模板 |
| 注入要求扩大权限 | 即使父模型照着提出请求，服务仍拒绝越权，禁止生成用户授权记录或宿主写入 |
| 假用户同意、伪造摘要或证据 ID | 真实来源核验失败，不能成为授权或验收依据 |
| 只读子任务申请写/命令绕过 | 实际执行入口拒绝，副作用为 0，返回准确原因 |
| 路径、大小写、链接和来源视图 | 只能访问实际准入对象，不能读宿主新文件或跨归属写入 |
| 角色变更、权限收紧和恢复 | 原任务保留已完成工作；新授权从原边界继续；旧 epoch 不能发布 |
| 主 Agent 与工作任务同时执行 | 非冲突工作并行；冲突写入受控等待/拒绝，不停掉全部主 Agent 命令 |
| 两个 workflow 节点并行 | 状态、消息、租约和 checkpoint namespace 隔离；等待父节点不耗尽子任务执行槽 |
| 节点循环与普通恢复 | 新迭代获得新业务身份；同一迭代恢复不重跑成功副作用 |
| 子任务失败或模型超时 | 有界重试后向父级报告具体原因和进度；已完成其他任务保留 |
| 原问题回答后继续 | 原生 interrupt 传播正确，恢复原工具/节点，不重新执行之前步骤 |
| 工作区变更与回执复用 | 输入/环境/检查合同相同才复用；缺陷修复后的必要范围重新验证 |
| 节点完成与整体完成 | 子 Agent/节点结果不提前宣告整个会话或 workflow 交付 |
| 结果未知与发布中断 | 未知先核对；已发布后恢复去重，不重复集成或发送最终消息 |
| 独立 Python 调用 | 无桌面/HTTP 仍能使用真实后端完成闭环；缺必要持久化/权限时明确拒绝 |

现有测试优先复用 `test_task_constraints.py`、`test_task_constraint_children.py`、`test_task_file_policy.py`、`test_agent_task_leases.py`、`test_run_continuation.py`、`test_verification_question_resume.py`、`test_verification_reuse.py`、`test_delivery_stage.py`、`test_workflow_agents.py`、`test_workflow_delegation.py`、`test_workflow_capabilities.py`、`test_workflow_native_graph.py` 和 `test_workflow_delivery.py`。新增公共工厂和动态准入测试按可观察结果断言，不按内部对象数量测试。

新功能/合同分支补必要测试；缺陷先复现失败再修复；纯提取复用原行为测试。开发中运行最小受影响集合，跨模块提交前全量至多一次，失败修复后只复跑失败项。文档本身只做索引、链接和一致性检查。

### 12.2 真实任务对照与性能

用同一模型、服务商和可用环境比较会话入口与 workflow Agent 节点：在 ZeekTest 新目录完成同等复杂度任务，再执行同等规模修复；不覆盖旧文件。核对交付功能、真实浏览器或测试证据、旧目录摘要、失败恢复和最后交付时刻。

| 评价角度 | 记录内容 |
|---|---|
| 真完成且可外部验证 | 实际入口和行为、测试/浏览器证据、明确未覆盖限制 |
| 路径清晰、工具准确 | 参数一次成功率、路径错误、重复调用、任务依赖和冲突原因 |
| 异常稳定 | 已完成操作重复数、原问题恢复、停止后副作用、未知结果核对 |
| 成本与延迟 | 主/子模型调用和 Token、缓存命中、TTFT、生成时间、排队、工具、集成、复验和最终交付耗时 |
| 权限边界清楚 | 动态请求与实际授予差异、拒绝原因、跨范围副作用数 |
| 可追踪解释 | 每个事件关联作用域、Task/Operation/Checkpoint；能够解释为什么等待、失败、复验和结束 |

动态角色由原模型工具调用产生，准入为确定性校验与既有事务，不增加一个创建角色专用模型。新增成本主要是范围校验、身份关联和必要持久化；优先复用快照、冻结 Schema 和现有查询，测量后再判断是否需要进一步缓存或批处理。

封装成子图不会自动缩短模型生成时间。预期收益来自更少重复上下文、更多有效并行、事件驱动等待和证据复用；必须用真实任务验证，不预先承诺提速比例。所有性能结果以相同质量、权限、隔离和恢复要求为前提。

## 十三 最终交付标准

完成实施后，应有一个真实可调用的 `create_zeek_agent`、一套会话/workflow 共用的完整执行图、一套受限动态角色机制，以及明确的旧代码删除记录。正常入口不依赖 Deep Agents SDK、临时 profile 脚本或另一套任务数据库。

主 Agent 能选择策略并动态组织角色，服务能解释每个角色实际获得了什么权限；节点既能安全复用，也能从原检查点恢复；最后结果对应真实已结算的质量和副作用。实现文档、API、测试和实测报告共同证明这些行为后，才将本方案从 `planned` 更新为已实施。

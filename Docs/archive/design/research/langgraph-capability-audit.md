---
status: historical
reviewed: 2026-10-13
---

> Historical / partially superseded. This page preserves the design, discussion or implementation evidence at its recorded stage. It is not the current behavior specification; use the current guides linked from the documentation home.

# LangGraph 核心能力核验

> Archived document: this page preserves a past design or dated evidence and does not define current behavior. See [current documentation](../../../START_HERE.md).


[返回文档总索引](../../legacy-documentation-home.md)

> 事实核验日期：2026-09-05。产品状态修订日期：2026-09-06。状态：定稿候选，已同步 D12–D18 及 D28–D35 的用户选择，待用户整体确认；不授权开始实现。
>
> 本文依据两个指定 MCP 服务检索的官方文档与 API reference；尚未安装、锁定或运行任何候选依赖组合。文档核验不代表已完成本地兼容性、恢复正确性、性能或跨平台验证。
>
> 本文记录核验时的能力与取舍，不是动态决策状态表；产品问题是否已经确认，以 [架构决策记录](../decisions/original-decisions.md) 为准，已确认事项不重复询问。

## 1. 核验方式与范围

完整阅读 [功能蓝图](../requirements/pre-design.md)，使用以下只读 MCP 工具核验核心图运行能力：

- `docs-langchain`：`search_docs_by_lang_chain` 搜索概念；`query_docs_filesystem_docs_by_lang_chain` 通过 `cat`、`head`、`rg` 读取官方 Python 文档及对应章节。
- `reference-langchain`：`search_api` 查找 Python 符号；`get_symbol` 核对签名、默认值、弃用说明及限制。

本次重点为 OSS Python 的 LangGraph 图、LangChain Agent、中间件及进程内流式运行。Provider、Store、SQLite、MCP 与 Skills 的详细核验见 [LangChain 集成能力核验](langchain-integrations-audit.md)。

判定标签：

| 标签 | 含义 |
|---|---|
| 已核验 | 官方文档与 API 支持该能力；具体依赖组合仍待运行验证 |
| 实验性 | 官方明确标为 experimental 或 beta，不能承诺接口及存储格式稳定 |
| 应用补充 | 原生能力可作为基础，但产品策略、持久化契约或安全措施需由 CoreService 实现 |
| 待决策 | 需求存在歧义或存在影响架构的取舍，必须与用户确认 |

### 1.1 D12–D18 对本核验的约束

| 决策 | 已确认的选择 | 本文落实方式 |
|---|---|---|
| D12 | 接受 v3 beta 事件流与新 `MCPAdapter` | 保留实验性说明，精确锁版本与薄适配；不再询问是否接受 beta |
| D13 | 外层 `StateGraph`、内层 `create_agent`；不引入 DeepAgents 包或其中间件 | 只复用 LangGraph／LangChain 本体能力；Deep Agents 组件明确排除 |
| D14 | 工作流类型化 I/O、受限表达式、有界循环 | 应用编译与校验契约，执行映射为原生图节点、条件边及状态 |
| D15 | super-step 前进、工作流节点断点；仅显式子图具备内部调试 | 所有子 Agent 保留公开事件和上下文，工具间接子图不承诺任意内部断点 |
| D16 | Skill 渐进读取、`use_skill` 兼容入口及明确指令边界 | 基于本体工具与上下文适配实现，不使用 Deep Agents `SkillsMiddleware` |
| D17 | token 预算优先的分层压缩，pin 超限暂停 | 复用摘要原语，保留分层目标，近期原文可缩短 |
| D18 | 自动记忆默认关闭；启用后成功任务且无待处理输入时后台提取 | 应用持久队列、去重、短会话摘要与失败通知；不把任务结束等同会话关闭 |

完整决策及后续状态以 [架构决策记录](../decisions/original-decisions.md) 为准；MCPAdapter 的协议与兼容边界见 [集成核验](langchain-integrations-audit.md)。

### 1.2 2026-09-06 产品边界修订

| 决策 | 已确认的选择 | 对能力复用的影响 |
|---|---|---|
| D28 | 回环监听、Host／Origin检查，无配对凭证；按用途授权网络，隔离stdio容器运行、宿主MCP显式受信任 | 服务入口和执行层落实；不把图API当网络沙箱 |
| D29 | Python／JS工作流代码节点移至V2 | V1五类节点为Agent／分支／审批／MCP／子图，遇code明确拒绝，Shell能力保留 |
| D30 | 重启自动续跑可确认安全任务，待审保持，不确定副作用暂停 | 原生恢复前先业务核对，既有成功操作不重复执行或重审 |
| D31 | V1非交互Shell及受控后台进程查询／停止，PTY V2 | 使用受控执行服务，不能绕过已核验的ShellToolMiddleware HITL限制 |
| D32 | V2增量优先原生DeltaChannel实测；更新扩权／执行依赖重审；同步授权跨设备重验证 | V1仅保留规划和接口，不提前实现市场、同步或增量存储 |
| D33 | 凭据仅系统钥匙环或env，不做口令解锁fallback | 不提供口令解锁接口，钥匙环不可用或env缺失明确诊断 |
| D34 | 默认Tavily，Brave可选 | 搜索选型已定，按已确认网络／凭据边界接入 |
| D35 | 整个技术栈方案已接受 | Python3.12、Pydantic2、SQLAlchemy2异步、aiosqlite、Alembic、HTTPX、PyYAML、jsonschema、python-jsonlogic、uv、setuptools、ruff、mypy、pytest；精确锁版及本地验证仍未执行 |

本次仅同步用户决策，没有重新查询或运行框架；2026-09-05的事实证据及实验性限制继续保留。凭据、搜索和整体技术栈选择已定；精确版本锁定、组合兼容及跨平台运行验证属于获准实施后的工作，不能声称已通过。

## 2. 推荐图结构与复用边界

### 2.1 外层 StateGraph，内层 create_agent

**已核验**：`langchain.agents.create_agent` 返回 `CompiledStateGraph`，负责模型／工具循环，并接入 middleware、结构化输出、Store 与 checkpoint。它可以作为外层图的子图节点。

**已确认（D13）**：保持蓝图六阶段职责，由外层 `StateGraph` 表达 Context Prepare、Intent Analyze、Plan、Execute、Verify、Response 的条件和流程；Execute 与专业子 Agent 使用 `create_agent`。阶段按已确认的任务与变更策略跳过并记录原因。这保留可编排阶段及工作流能力，同时复用原生 Agent 循环。不安装或引用 DeepAgents 包及其中间件。

关键签名片段：

```python
from langchain.agents import create_agent

create_agent(
    model,
    tools,
    system_prompt=system_prompt,
    middleware=middleware,
    response_format=response_schema,
    state_schema=agent_state_schema,
    context_schema=runtime_context_schema,
    checkpointer=checkpointer,
    store=store,
    name=agent_name,
)
```

`state_schema` 应扩展 `AgentState`；运行时上下文通过 `context_schema` 与调用时 `context` 提供。权限服务、凭据等运行时依赖不能仅因需要工具访问就放入可序列化的消息 State。

**蓝图修正**：第9章示例中的 `langgraph.prebuilt.create_react_agent` 已弃用，应使用 `langchain.agents.create_agent`，提示词参数为 `system_prompt`。外层 `StateGraph` 无须替换。

依据：[create_agent API](https://reference.langchain.com/python/langchain/agents/factory/create_agent)、[LangGraph v1 迁移](https://docs.langchain.com/oss/python/migrate/langgraph-v1)。

### 2.2 并行调度与独立子 Agent

**已核验**：`Send(node, arg)` 可在条件边中按运行时任务列表 fan-out；`arg` 可不同于父图 State，结果由相应 reducer 合并。

```python
from langgraph.types import Send

dispatches = [Send("worker", task_input) for task_input in task_inputs]
```

`Send` 是图调度原语，并不自动把任意 `delegate_task` 工具转换成调度节点。对话内委托可使用工具包装专业 Agent，固定或动态工作流并行可使用 `Send`；应按监控与调试要求选择，避免实现两套等价委托引擎。

**应用补充**：子 Agent 的角色允许列表、强制 `@` 调用、递归深度、并发预算、权限取交集、文件冲突防护及结果摘要属于产品策略。LangGraph 并行不会隔离同一真实工作区的文件写入。

依据：[Send API](https://reference.langchain.com/python/langgraph/types/Send)。

### 2.2.1 不依赖 Deep Agents 的委托路径

**已核验**：LangChain 本体官方 subagents 指南直接采用 `langchain.tools.tool` 包装 `create_agent`，只向子 Agent 传递任务描述及必要输入，返回最终结果；主 Agent 可在同轮调用多个子 Agent。其输入隔离和工具调用机制不依赖 Deep Agents。本文的“调用独立”指每次不积累前次任务消息，持久化仍按第2.3节选择，不能误写为 `checkpointer=False`。

对话委托使用本体工具包装具名 `create_agent`；工作流显式子图与 VERIFY fan-out 复用 `StateGraph`／`Send`。父级 v3 的 `stream.subgraphs`、`subgraph.messages`、`subgraph.values` 及生命周期事件用于公开执行记录；`create_agent(name=...)` 提供具名子图信息。这里使用 LangGraph `stream.subgraphs`，不依赖产品专用的 `stream.subagents`。

**应用补充**：记录调用 ID、Agent 名称、工具调用关联、输入来源与摘要，持久化公开事件及允许展示的上下文。权限交集、并发控制与上下文裁剪由统一服务执行策略负责。工具包装下的流式可观察性不等于可静态检查每个内部 checkpoint，仍遵循 D15 的显式子图调试边界。该组合尚待本地集成验证。

依据：[LangChain 本体 subagents 指南](https://docs.langchain.com/oss/python/langchain/multi-agent/subagents)、[LangGraph 子图流式投影](https://docs.langchain.com/oss/python/langgraph/event-streaming#stream-subgraphs)、[create_agent API](https://reference.langchain.com/python/langchain/agents/factory/create_agent)。

### 2.3 子图持久化模式不是同一件事

| 子图 checkpointer 设置 | 已核验语义 | 本项目影响 |
|---|---|---|
| `None`，默认 | 每次调用独立，调用内继承父图持久化，支持 interrupt 和并行 | 优先用于一次性专业委托 |
| `True` | 同线程内跨调用积累状态 | 同一有状态子图并行调用会发生 checkpoint namespace 冲突 |
| `False` | 完全不保存 checkpoint | 不支持 interrupt 与崩溃恢复，不能用来替代“上下文独立” |

父图必须配置持久化 checkpointer 才能获得相应持久化能力。

**限制**：通过工具间接调用的子图仍可向顶层传播 interrupt，但 `get_state(config, subgraphs=True)` 的 State 检查要求静态发现子图，不能承诺与直接添加图节点同样的检查体验。默认子图在父级时间旅行中被视为整体；若要求子 Agent 内部节点间时间旅行，需要专门设计其 checkpoint 历史与稳定 namespace。

依据：[子图持久化与检查](https://docs.langchain.com/oss/python/langgraph/use-subgraphs)、[子图时间旅行](https://docs.langchain.com/oss/python/langgraph/use-time-travel)。

### 2.4 工作流声明与有界循环

**已确认（D14／D29）／应用补充**：每个节点声明类型化输入与输出，编译时检查边的数据映射、必需字段、分支覆盖及子图契约；执行时校验不可信工具或模型输出。条件节点仅接受受限表达式，不能通过配置字符串执行任意宿主 Python／JS。D29最新决定将Python／JS工作流代码节点移至V2；V1仅Agent、分支、审批、MCP、子图五类，导入含code节点的定义明确返回 `node_type_not_supported`，不能静默跳过。Agent的受控Shell工具继续属于V1。

LangGraph 原生提供节点、条件边、循环、`Send`、reducer 及运行步数限制；Zeek 的 YAML／JSON schema、表达式语法、每个循环的上限和跳过时替代输出，是 CoreService 的声明与校验层。循环必须有显式计数／退出状态及有限预算；图级递归限制作为最后保护，不能替代业务循环上限。

依据：[LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api)、[Send API](https://reference.langchain.com/python/langgraph/types/Send)。

## 3. 事件流与 SSE

### 3.1 v3 存在，但仍有实验性标记

**已核验／实验性**：Python `stream_events(version="v3")` 与 `astream_events(version="v3")` 均存在。官方指南推荐 v3 作为常用进程内流式消费方式；API reference 同时保留 experimental 警告。不能将 v3 误判为不存在，也不能将其写为已稳定接口。

FastAPI 异步路径采用下列调用形态：

```python
stream = await graph.astream_events(
    input_data,
    config=config,
    version="v3",
    context=runtime_context,
    durability="sync",
)
```

`astream_events` 的 v3 返回值是需 await 的运行流对象，不能直接套用旧版异步事件迭代器调用形态。v3 自行管理底层 `stream_mode` 与 `subgraphs`，传入这两个参数会抛出 `TypeError`。

**已确认（D12）**：V1 采用实验性 v3，通过独立事件适配层转换为 CoreService 版本化 SSE 契约，并精确锁定兼容版本。不再把 beta 接受度作为待回答问题；beta 标记和升级验证要求继续保留。新 MCPAdapter 的采用及限制单独记录于集成核验。

依据：[事件流指南](https://docs.langchain.com/oss/python/langgraph/event-streaming)、[异步 API](https://reference.langchain.com/python/langgraph/pregel/main/Pregel/astream_events)、[同步 API 与参数限制](https://reference.langchain.com/python/langgraph/pregel/main/Pregel/stream_events)。

### 3.2 投影核对

| 蓝图中的投影 | 核验结果 |
|---|---|
| `message.text` | 支持正文增量 |
| `message.reasoning` | 支持 Provider 实际公开的 reasoning 内容 |
| `message.tool_calls` | 支持模型生成的工具参数增量 |
| `stream.tool_calls` | `create_agent` 默认提供；普通 `StateGraph` 需注册内置 `ToolCallTransformer` |
| `stream.subgraphs` | 支持发现嵌套图执行及消费其消息、State |
| `stream.values` | 每步 State 快照 |
| `stream.interrupts`／`stream.interrupted` | 运行暂停后的 interrupt 内容与标记 |
| `message.output.usage_metadata` | 可读取模型返回的 usage；不能假定每个 Provider 均提供完整字段 |

普通图使用现成工具投影：

```python
from langgraph.prebuilt import ToolCallTransformer

stream = await graph.astream_events(
    input_data,
    config=config,
    version="v3",
    transformers=[ToolCallTransformer],
)
```

多个投影可以并发消费，彼此不抢事件。如果要求正文、reasoning、工具参数保持严格到达顺序，应消费运行流原始协议事件，再由适配器按序映射。原始协议 `seq` 仅在一次运行内严格递增，不能直接当跨恢复运行或全局事件 ID。

**应用补充**：SSE 重连后的持久化补发、客户端游标、事件保留期限、背压、断线时是否继续运行，以及跨进程恢复，均需要服务契约与事件存储支持。不能因为采用 SSE 就承诺事件自动无损重放。

**限制**：v3 外层图内嵌旧 `stream(stream_mode="messages")` 存在 token 级流不完整的问题；内层应统一使用 v3，或采用 API reference 指定的显式模型流式方式。

依据：[事件流协议与投影](https://docs.langchain.com/oss/python/langgraph/event-streaming)、[create_agent 默认 transformer](https://reference.langchain.com/python/langchain/agents/factory/create_agent)、[嵌套限制](https://reference.langchain.com/python/langgraph/pregel/main/Pregel/stream_events)。

### 3.3 可视化数据的真实性边界

**应用补充**：State 快照可以说明实际注入了哪些历史消息、记忆和 Skill，不能证明模型内部真实依赖或引用了哪些消息。上下文依赖图应明确为“输入来源与注入关系”，若需回答引用，应另设计可验证来源标记。

蓝图“完整思维链”应定义为 Provider 公开提供的 reasoning 或 reasoning summary；服务不能承诺取得模型未公开的内部推理。某模型不返回 reasoning 时，应通过能力声明与事件缺省表达。

## 4. 审批、干预与调试

### 4.1 动态 interrupt 与恢复

**已核验**：复用 `interrupt(JSON payload)` 与同一 `thread_id` 的 `Command(resume=...)`。

```python
from langgraph.types import Command, interrupt

decision = interrupt(approval_payload)
resume_input = Command(resume=decision_payload)
```

多并发审批可使用 interrupt ID 到答复的映射。恢复节点时会从节点开头重新执行，不能理解为恢复到 Python 任意指令位置。因此：

- 审批之前的副作用必须幂等，或拆为独立节点／任务。
- 不用裸 `try/except` 吞掉 interrupt 的控制异常。
- 同一节点内多个 interrupt 的顺序必须稳定。
- 普通新一轮输入使用输入 dict；不能将 `Command(update=...)` 当作多轮继续接口。

依据：[interrupt 指南](https://docs.langchain.com/oss/python/langgraph/interrupts)。

### 4.2 工具审批中间件

**已核验**：`HumanInTheLoopMiddleware(interrupt_on=...)` 支持 approve、edit、reject、respond；配置的 `when` 谓词可动态决定某次工具调用是否需要审批。

```python
from langchain.agents.middleware import HumanInTheLoopMiddleware

approval_middleware = HumanInTheLoopMiddleware(
    interrupt_on=tool_approval_rules,
)
```

**应用补充**：路径／网络／工具权限判定、批准指纹、授权范围、有效期和撤销由 CoreService 负责，再复用中间件完成暂停与恢复。未在 `interrupt_on` 中列出的工具默认自动批准，因此这个中间件不是完整安全边界；工具执行前仍需权威权限检查。edit 后的参数也必须重新校验。

依据：[HumanInTheLoopMiddleware API](https://reference.langchain.com/python/langchain/agents/middleware/human_in_the_loop/HumanInTheLoopMiddleware)。

### 4.3 用户停止与服务关闭

**已核验**：`RunControl.request_drain()` 可请求在当前 super-step 完成后保存可恢复 checkpoint 并停止，运行通过 `GraphDrained` 表示提前排空。文档要求 `langgraph>=1.2`。每次运行创建新的控制对象。

```python
from langgraph.runtime import RunControl

control = RunControl()
control.request_drain("user_intervention")
```

**应用补充**：软停止、立即取消、追加消息是不同产品动作。协作式 drain 不会立即杀死执行中的 shell 进程树，也不是任意外部 API 的回滚机制。工具超时、强制取消、部分执行结果与副作用核对需服务执行层实现。

依据：[优雅停止](https://docs.langchain.com/oss/python/langgraph/fault-tolerance#graceful-shutdown)、[RunControl API](https://reference.langchain.com/python/langgraph/runtime/RunControl)。

### 4.4 工作流调试

**已核验**：静态 `interrupt_before`、`interrupt_after` 支持节点断点；`get_state`、`get_state_history` 与 `update_state` 支持检查及分支探索。

**已确认（D15）**：并行图的单步按 super-step 前进，提供工作流节点断点与 State 检查；仅显式子图提供内部断点／调试能力。子 Agent 保留完整公开事件及允许展示的上下文，工具间接调用子图不承诺任意内部历史 checkpoint 调试。显式子图的历史回溯仍需第2.3节所述 checkpoint 配置与稳定 namespace。

依据：[断点调试](https://docs.langchain.com/oss/python/langgraph/interrupts#debugging-with-interrupts)、[时间旅行](https://docs.langchain.com/oss/python/langgraph/use-time-travel)。

## 5. 错误处理、重试与恢复

### 5.1 模型与工具

**已核验**：优先使用原生 `ModelRetryMiddleware`、`ModelFallbackMiddleware`、`ToolErrorMiddleware` 和按需配置的 `ToolRetryMiddleware`。

```python
from langchain.agents.middleware import ModelRetryMiddleware

retry = ModelRetryMiddleware(
    max_retries=3,
    initial_delay=1.0,
    backoff_factor=2.0,
    on_failure="error",
)
```

`ModelRetryMiddleware.max_retries` 是初次调用以外的重试次数；`RetryPolicy.max_attempts` 包含初次调用。蓝图“重试3次”需要明确采用哪一种含义。若要求严格 1／2／4 秒，需处理默认 jitter；更建议保留抖动并将时间描述为近似退避。

重试中间件默认 `on_failure="continue"` 会产生错误 AIMessage。若下一步依赖 fallback 捕获异常，需要传播错误，并验证 middleware 包装顺序。应统一 Provider SDK、中间件与节点重试预算，防止重复叠加。

`ToolErrorMiddleware` 可将可恢复错误转换为 `ToolMessage(status="error")`，让模型调整参数或方案；未知异常可继续传播。文档标注其要求 `langchain>=1.3.14`。权限错误、取消和系统故障不能全部当作普通工具失败让模型无限重试。

依据：[模型重试 API](https://reference.langchain.com/python/langchain/agents/middleware/model_retry/ModelRetryMiddleware)、[模型 fallback API](https://reference.langchain.com/python/langchain/agents/middleware/model_fallback/ModelFallbackMiddleware)、[工具错误中间件](https://docs.langchain.com/oss/python/langchain/middleware/built-in#tool-error)。

### 5.2 工作流节点

**已核验**：`StateGraph.add_node` 支持 `retry_policy`、`timeout`、`error_handler`。执行顺序为节点失败、按策略重试、重试耗尽后进入 error handler；恢复分支可用 `Command` 更新 State 并路由。

```python
builder.add_node(
    "worker",
    worker,
    retry_policy=retry_policy,
    timeout=timeout_policy,
    error_handler=recovery_handler,
)
```

节点 timeout 只支持 async 节点；同步节点不能在进程内安全取消。节点 timeout 与 error handler 文档要求 `langgraph>=1.2`。

**应用补充**：“失败后暂停”“跳过”“终止”须定义输出缺失时的下游行为、审批内容和重入语义，再映射到原生机制。不能仅增加通用 skip 按钮就声称任意节点均可安全跳过。

依据：[故障容错指南](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)、[add_node API](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/add_node)。

### 5.3 checkpoint 与时间旅行

**蓝图修正**：完整 State checkpoint 位于 super-step 边界；并行节点完成后写入的是 task 级 pending writes。恢复失败 super-step 时，已成功节点可复用持久化结果。不能把每条节点完成事件都视为完整的可分叉 checkpoint。

`durability="sync"` 会在下一步前持久化；`"async"` 存在执行中崩溃未落盘的窗口；`"exit"` 无法承诺运行中崩溃的中间点恢复。具体模式需与性能要求一起确认。

时间旅行会重新执行 checkpoint 之后的模型、工具、API 调用与 interrupt。`update_state` 创建新分支而非覆盖旧历史。**图分叉不会自动还原真实工作区文件，也不等同新建产品会话**；文件快照、worktree、变更接受／拒绝、会话树及批准继承需要应用层设计。

依据：[checkpointer 机制](https://docs.langchain.com/oss/python/langgraph/checkpointers)、[时间旅行语义](https://docs.langchain.com/oss/python/langgraph/use-time-travel)。

**产品决定（D30）**：重启时先核对持久业务记录、图状态及副作用账本，再自动续跑可判定安全的任务和持久队列；待审维持待审，不确定副作用暂停。已成功且可核对的同一操作复用结果、不重复审批，实时撤销和权限上限继续检查。这是应用恢复策略，不能把它表述为框架自动提供端到端exactly-once。

## 6. 上下文与增量存储

### 6.1 SummarizationMiddleware

**已核验**：支持按 tokens、messages 或模型输入窗口 fraction 触发，保留近期消息，配置摘要模型、token counter 和 summary prompt；其裁剪会保持 AI／Tool 配对。

```python
from langchain.agents.middleware import SummarizationMiddleware

summarizer = SummarizationMiddleware(
    model=summary_model,
    trigger=("fraction", 0.85),
    keep=("tokens", recent_history_budget),
)
```

**已确认（D17）／应用补充**：采用 token 预算优先的分层策略，保留近期原文、中期摘要、远期事实的目标；预算不足时可缩短近期原文，固定20／50轮不再作为硬保留承诺。pin 消息不静默丢弃；pin 自身超出可用预算时明确暂停，等待用户处理。摘要、工具调用配对、pin 及稳定指令的预算由统一上下文编排层协调。

20 messages 不等于20轮用户对话。上例 `recent_history_budget` 是应用计算并校验的近期历史预算，不能假定中间件自动为所有系统提示词、工具 schema、记忆和输出预留空间。fraction 触发需要可靠模型窗口信息；使用自定义 Provider 时不能假定可自动得知。手动预览和摘要审计仍属于应用能力。

`RemoveMessage` 原生支持消息删除，但不是任意自定义裁剪的合法性保证。官方要求调用方确保删除后的 user 起始要求及 tool-call/result 配对等符合 Provider 限制。

依据：[SummarizationMiddleware API](https://reference.langchain.com/python/langchain/agents/middleware/summarization/SummarizationMiddleware)、[删除消息限制](https://docs.langchain.com/oss/python/langchain/short-term-memory#delete-messages)。

### 6.2 V2 优先评估原生 DeltaChannel

**已核验／实验性；D32已确认规划**：LangGraph 已有 `DeltaChannel`，将累计通道的 checkpoint 内容替换为增量重建机制，并定期保存快照。V2优先评估与实测该原生能力，不先自建JSON Patch checkpoint；V1不因此提前启用增量存储。

```python
from langgraph.channels.delta import DeltaChannel

channel = DeltaChannel(reducer, snapshot_frequency=1000)
```

reducer 必须确定性且满足批次不变性。原生通道的 API 与磁盘表示仍标为 beta；不能无验证启用到持久化升级路径。历史重建依赖祖先 writes，保留“最近 N 个 checkpoint”时必须保护依赖链或先形成可独立重建快照。空间节约80%需要以项目实际数据测量，不能作为已验证收益。

依据：[DeltaChannel API](https://reference.langchain.com/python/langgraph/channels/delta/DeltaChannel)、[checkpoint 优化与裁剪约束](https://docs.langchain.com/oss/python/langgraph/checkpointers#optimize-checkpoint-storage)。

### 6.3 Skill 渐进加载与指令边界

**已确认（D16）／应用补充**：先提供 Skill 名称和描述索引，选用时通过受权限约束的 `read_file` 读取正文及引用资源；保留 `use_skill` 作为相同加载服务的兼容入口。激活状态、去重、来源与引用关系写入可审计上下文记录。索引本身不能使模型“无任何可观察动作自动加载任意文件”，渐进加载必须有明确读取／激活路径。

使用 LangChain 本体工具、`create_agent` 的上下文与中间件扩展点实现薄适配，**不使用 Deep Agents `SkillsMiddleware` 或任何 DeepAgents 依赖**。协议发现、格式校验与目录优先级见 [集成核验](langchain-integrations-audit.md)。

服务权限构成执行上限，用户明确指令、项目／用户 AGENTS 指令、Skill 指令、外部数据按已确认的层级组织。Skill、自动记忆、工具结果和外部内容不能覆盖用户明确指令或隐含提高工具权限；后注入并不自动获得更高权威。

依据：[create_agent 本体扩展接口](https://reference.langchain.com/python/langchain/agents/factory/create_agent)、[LangChain 工具指南](https://docs.langchain.com/oss/python/langchain/tools)。

### 6.4 成功任务后的后台记忆

**已确认（D18）／应用补充**：自动提取默认关闭；开启后，在任务成功且没有待处理输入时异步排队，按任务及摘要版本去重。短任务没有现成摘要时生成摘要，再进行结构化提取；服务退出后保留待处理队列，下次启动继续。连续三次失败通知用户。

长期会话不需要关闭才触发提取，客户端断线也不是提取触发依据。Store 提供跨线程存取，`create_agent` 可负责结构化提取调用，但“任务成功”判定、排队、去重、重试和旧知识更新均由应用层负责。详细存储契约见 [集成核验](langchain-integrations-audit.md)。

## 7. 其他现成中间件候选

以下组件已在官方文档确认存在，采用范围必须遵守 D13。不引入 DeepAgents 包或其中间件；LangChain 本体组件也需要满足实际能力与安全边界，不能仅因同属官方生态便直接投入使用。

| 候选 | 可复用职责 | 必须验证的差异 |
|---|---|---|
| `TodoListMiddleware` | 任务计划及状态跟踪 | 与六阶段 State、计划产物的关系 |
| `ShellToolMiddleware` | 已核验存在，但不能直接作为本项目 `run_shell` | 官方明确当前持久 shell 不支持 interrupt／HITL；见第7.1节 |
| `FilesystemFileSearchMiddleware(use_ripgrep=True)` | Glob／Grep 搜索 | `.gitignore`、打包 rg、路径权限、输出协议 |
| `ContextEditingMiddleware`／`ClearToolUsesEdit` | 旧工具结果清理 | 原始审计记录保留、截断策略、pin |
| Deep Agents `FilesystemMiddleware` | 已排除 | D13 明确不引入其包／中间件，不继续评估接入 |
| Deep Agents `SubAgentMiddleware` | 已排除 | 子 Agent 使用第2.2.1节的 LangChain 本体委托路径 |
| Deep Agents `SkillsMiddleware` | 已排除 | Skill 使用第6.3节的渐进读取及兼容入口 |

已排除的组件仅保留为审计记录，不构成依赖建议。其余本体组件的适配验证不改变已确认的完整功能范围。

依据：[官方内置中间件目录与示例](https://docs.langchain.com/oss/python/langchain/middleware/built-in)。

### 7.1 ShellToolMiddleware 的明确阻碍

补充核验使用 docs-langchain 读取官方 `built-in#shell-tool`，其中明确说明当前持久 shell 会话不能与 interrupt／human-in-the-loop 配合。reference-langchain 的 API 表明其暴露单个长生命周期 shell，默认 `HostExecutionPolicy`，默认 shell 命令由实现选择 bash；输出 redaction 在执行后发生，不能防止宿主模式的数据外发。

因此不能将 `ShellToolMiddleware` 直接列为已可满足审批、恢复与跨平台要求的 `run_shell`。CoreService 采用本体工具／原生 interrupt 接口连接受控执行服务，由执行服务负责容器或显式本机执行、进程生命周期、超时、取消与结果记录；具体执行后端仍须适配和验证。这个边界是已核验不匹配后的必要应用能力，不是自行重写 LangGraph 的工具循环或审批协议。

**已确认（D31）**：V1非交互Shell提供实时stdout／stderr、退出码、超时、进程树取消与受控后台进程ID、查询、停止。后台化仍受权限、预算、代次和重启核对约束；PTY与交互终端留至V2。D29只调整工作流code节点交付阶段，不取消这些Shell功能。

依据：[官方 shell 限制](https://docs.langchain.com/oss/python/langchain/middleware/built-in#shell-tool)、[ShellToolMiddleware API](https://reference.langchain.com/python/langchain/agents/middleware/shell_tool/ShellToolMiddleware)。

## 8. OSS 与 Agent Server 的边界

本文的图编排、checkpoint、interrupt、原生 middleware 和进程内 event streaming 均属于已核验的 Python 库能力。

LangSmith／Agent Server 的部署、远程 runs API、服务器任务调度、服务端取消策略、线程复制或裁剪扩展，不应因为官方同站点存在对应文档，就视为一个普通 FastAPI 进程已自动具备。CoreService 若保持自有 FastAPI 服务，需要自行实现产品运行记录、请求幂等、调度控制、REST、SSE 补发等服务职责；后续若考虑采用 Agent Server，应作为单独技术决策。

## 9. 已确认决策后的验证工作

D12–D18及D28–D35已确认选择见第1.1／1.2节，不重复询问。工作区副本、干预／取消与Plan权限边界遵循决策记录；V1五类工作流节点与受控Shell并存。D32同时确认V2更新新增权限／执行依赖仍审查、同步授权跨设备重验证，不能用SemVer或同步代替授权。凭据仅系统钥匙环／env，搜索默认Tavily／Brave可选，整体技术栈已接受；本文为待整体确认的定稿候选，不代表代码已获准或精确版本兼容已验证。

代码获准后，先精确锁定版本并进行最小兼容验证：无 DeepAgents 依赖的外层图与 create_agent 子图流、并行委托恢复、审批拒绝／编辑、多中断映射、重试与 fallback 次数、软停止／硬取消、checkpoint 与文件副作用一致性；同时验证表达式限制／循环预算、显式子图调试、pin 超限暂停、Skill 权限边界、后台记忆去重与重启续队列。DeltaChannel 在实际启用前另验证历史重建、分叉及保留策略。

验证记录：本轮仅完成官方文档与 API 核验，未执行本地兼容测试或完整测试集；没有修改蓝图或实现代码。

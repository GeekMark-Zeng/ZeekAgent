---
status: current
reviewed: 2026-10-13
---

# CoreService SSE 事件参考

[返回文档总索引](../../README.md)

订阅入口为 `GET /api/v1/events`，响应 `text/event-stream`。每个 `data` 为一个 ServerEvent JSON 对象；这是持续的 SSE 文本流，不是 JSON 数组。`x-json-event-schema` 仅帮助工具找到 JSON 载荷定义，OpenAPI 3.1 不会因此自动校验整段流。完整订阅参数见 [API 参考](operations.md#streamevents)。

## 子任务事件的三个分支

API rc.82 的 `SubagentEventPayload` 使用必填 `kind` 区分三个严格载荷，不再让任务消息事件套用调用事件字段：

| kind | 内容 | 约束 |
|---|---|---|
| `invocation` | Invocation 身份、父调用、Agent 名称、Run 状态、摘要和上下文地址 | 不包含任务消息游标。 |
| `task` | `cancel_requested`、task/development 身份、任务状态及修订号 | 这一分支表示任务取消请求；普通任务状态流转保留在持久任务协调日志中。 |
| `message` | `message_queued` 或 `message_delivered`、task/development 身份及消息游标 | 排队含具体 message_id；送达确认的 message_id 为 null，游标表示检查点确认后的累计进度。 |

生产者使用严格模型，三个分支均拒绝无关字段。消息幂等、事件排序、检查点确认和重放语义保持不变；没有新增重复通知。客户端根据通知刷新相关资源，任务身份与调用身份分别处理，不把 TaskStatus 当作 RunStatus。字段细节见[生成模型](api-models.md#subagenteventpayload)，变更经过见[rc.82 记录](breaking-changes.md)。

## 事件信封与类别

```text
id: cursor_01
event: message.delta
data: {"schema_version":"1.0","event_id":"evt_01","sequence":1042,"session_id":"session_01","turn_id":"turn_01","run_id":"run_01","job_id":null,"generation":1,"invocation_id":"inv_01","attempt_id":"attempt_01","timestamp":"2026-09-06T00:00:00Z","type":"message.delta","payload":{"message_id":"msg_01","block_id":"block_01","delta_index":0,"text":"Hello"}}
```

`ApprovalEvent` 的 Run/Job 所有者互斥：Run 审批携带 session_id/run_id/generation，job_id 为 null；Job 审批携带 job_id，其余三个字段为 null。

| Event | Payload | Envelope |
|---|---|---|
| `run.created` | [RunEventPayload](api-models.md#runeventpayload) | [RunEvent](api-models.md#runevent) |
| `run.status` | [RunEventPayload](api-models.md#runeventpayload) | [RunEvent](api-models.md#runevent) |
| `run.finished` | [RunEventPayload](api-models.md#runeventpayload) | [RunEvent](api-models.md#runevent) |
| `attempt.started` | [AttemptEventPayload](api-models.md#attempteventpayload) | [AttemptEvent](api-models.md#attemptevent) |
| `attempt.finished` | [AttemptEventPayload](api-models.md#attempteventpayload) | [AttemptEvent](api-models.md#attemptevent) |
| `message.delta` | [MessageDeltaEventPayload](api-models.md#messagedeltaeventpayload) | [MessageDeltaEvent](api-models.md#messagedeltaevent) |
| `reasoning.delta` | [MessageDeltaEventPayload](api-models.md#messagedeltaeventpayload) | [MessageDeltaEvent](api-models.md#messagedeltaevent) |
| `message.completed` | [MessageCompletedEventPayload](api-models.md#messagecompletedeventpayload) | [MessageCompletedEvent](api-models.md#messagecompletedevent) |
| `message.failed` | [MessageFailedEventPayload](api-models.md#messagefailedeventpayload) | [MessageFailedEvent](api-models.md#messagefailedevent) |
| `tool_call.delta` | [ToolCallDeltaEventPayload](api-models.md#toolcalldeltaeventpayload) | [ToolCallDeltaEvent](api-models.md#toolcalldeltaevent) |
| `tool.execution` | [ToolExecutionEventPayload](api-models.md#toolexecutioneventpayload) | [ToolExecutionEvent](api-models.md#toolexecutionevent) |
| `subagent.event` | [SubagentEventPayload](api-models.md#subagenteventpayload) | [SubagentEvent](api-models.md#subagentevent) |
| `workflow.node` | [WorkflowNodeEventPayload](api-models.md#workflownodeeventpayload) | [WorkflowNodeEvent](api-models.md#workflownodeevent) |
| `phase.change` | [PhaseEventPayload](api-models.md#phaseeventpayload) | [PhaseEvent](api-models.md#phaseevent) |
| `approval.request` | [ApprovalEventPayload](api-models.md#approvaleventpayload) | [ApprovalEvent](api-models.md#approvalevent) |
| `approval.resolved` | [ApprovalEventPayload](api-models.md#approvaleventpayload) | [ApprovalEvent](api-models.md#approvalevent) |
| `input.request` | [InputRequestEventPayload](api-models.md#inputrequesteventpayload) | [InputRequestEvent](api-models.md#inputrequestevent) |
| `input.accepted` | [InputProgressEventPayload](api-models.md#inputprogresseventpayload) | [InputProgressEvent](api-models.md#inputprogressevent) |
| `input.applied` | [InputProgressEventPayload](api-models.md#inputprogresseventpayload) | [InputProgressEvent](api-models.md#inputprogressevent) |
| `checkpoint.confirmed` | [CheckpointEventPayload](api-models.md#checkpointeventpayload) | [CheckpointEvent](api-models.md#checkpointevent) |
| `recovery.required` | [RecoveryEventPayload](api-models.md#recoveryeventpayload) | [RecoveryEvent](api-models.md#recoveryevent) |
| `token.usage` | [UsageEventPayload](api-models.md#usageeventpayload) | [UsageEvent](api-models.md#usageevent) |
| `context.changed` | [ContextEventPayload](api-models.md#contexteventpayload) | [ContextEvent](api-models.md#contextevent) |
| `context.compressed` | [ContextEventPayload](api-models.md#contexteventpayload) | [ContextEvent](api-models.md#contextevent) |
| `memory.changed` | [MemoryEventPayload](api-models.md#memoryeventpayload) | [MemoryEvent](api-models.md#memoryevent) |
| `changeset.changed` | [ChangeSetEventPayload](api-models.md#changeseteventpayload) | [ChangeSetEvent](api-models.md#changesetevent) |
| `artifact.created` | [ArtifactEventPayload](api-models.md#artifacteventpayload) | [ArtifactEvent](api-models.md#artifactevent) |
| `job.status` | [JobEventPayload](api-models.md#jobeventpayload) | [JobEvent](api-models.md#jobevent) |
| `process.status` | [ProcessStatusEventPayload](api-models.md#processstatuseventpayload) | [ProcessStatusEvent](api-models.md#processstatusevent) |
| `process.output` | [ProcessOutputEventPayload](api-models.md#processoutputeventpayload) | [ProcessOutputEvent](api-models.md#processoutputevent) |
| `mcp.status` | [McpStatusEventPayload](api-models.md#mcpstatuseventpayload) | [McpStatusEvent](api-models.md#mcpstatusevent) |
| `configuration.changed` | [ConfigurationEventPayload](api-models.md#configurationeventpayload) | [ConfigurationEvent](api-models.md#configurationevent) |

## 消息增量 envelope 示例

下表针对 `message.delta/reasoning.delta`。服务级事件可以没有 Run，Job 事件可以只关联 Job；这些字段是否允许 null，须以目录中各事件模型为准，不能把消息事件的约束套到所有事件上。

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `schema_version` | `"1.0"` | 是 | - |  |
| `event_id` | [Id](api-models.md#id) | 是 | - |  |
| `sequence` | integer | 是 | - |  minimum=1 |
| `session_id` | [Id](api-models.md#id) | 是 | - |  |
| `turn_id` | [Id](api-models.md#id) / null | 是 | - |  |
| `run_id` | [Id](api-models.md#id) | 是 | - |  |
| `job_id` | [Id](api-models.md#id) / null | 是 | - |  |
| `generation` | integer | 是 | - |  minimum=1 |
| `invocation_id` | [Id](api-models.md#id) / null | 是 | - |  |
| `attempt_id` | [Id](api-models.md#id) / null | 是 | - |  |
| `timestamp` | string (date-time) | 是 | - |  |
| `type` | `message.delta / reasoning.delta` | 是 | - |  |
| `payload` | [MessageDeltaEventPayload](api-models.md#messagedeltaeventpayload) | 是 | - |  |

## 订阅、游标和补发

`session_id` 与 `run_id` 最多指定一个；均省略时订阅本机服务事件。SSE 的 `id` 是不透明游标，`sequence` 是事件提交顺序，过滤后可以不连续。时间只用于展示，不能作为顺序或去重依据。删除旧事件不得复用已提交 sequence。

连接断开后用最后成功处理的 `id` 作为 `Last-Event-ID`。D37 已确认：非空 `Last-Event-ID` 优先于 URL 中的 `after`；请求头为空或缺省时才使用 `after`。选中的游标无效时返回错误，不静默回退。原生 EventSource 自动重连会保留初始 URL 并更新该请求头，因此二者不同属于正常情况。服务在保留窗口内至少交付一次，重复补发是正常情况；默认细粒度事件保留 7 天。

D36 已确认：首次未提供任何游标时，Run 订阅回放该 Run 仍保留的全部事件；服务/会话订阅从当前时刻开始。服务/会话客户端应先建立事件流，再读取资源和历史，通过活动 Run 快照补齐状态，避免订阅与读取之间丢失变化。

如果游标已过期、过滤条件不匹配或数据库恢复后 epoch 不同，在发送 SSE 头之前返回错误。过期为 410，附 `snapshot_url` 与可用游标；过滤不匹配为 400。客户端读取业务快照，从 `snapshot_cursor` 之后续订。不得静默跳到最新事件而丢掉中间状态。

已有 Run 的快照来自 `GET /api/v1/runs/{run_id}/snapshot`。服务/会话级订阅过期时，重新建立该范围的实时订阅，再读取相应资源列表及当前活跃 Run 快照；错误中的快照链接说明需恢复的范围。快照分页链接与游标绑定同一读视图。

D38 已确认：Run 快照还包含 `questions` 与 `inputs`。问题保留提示、输入 schema、代次和状态；输入保留原文及 pending/applied/rejected/superseded 状态。两者不随 SSE 过期删除，大集合通过 `/runs/{id}/questions`、`/runs/{id}/inputs` 的固定分页读回，回答不依赖重新收到旧的 input.request 事件。

心跳采用 SSE 注释帧，不消耗业务 sequence。慢消费者达到队列上限时断开后补发，不能令 Agent 执行被一个慢客户端无限阻塞。SSE 响应头发送后，不能再把 HTTP 410/500 塞入正文冒充普通响应。

## 去重、尝试与代次

| 对象 | 客户端去重键 | 处理 |
|---|---|---|
| 事件 | event_id 或同一 epoch 内 sequence | 先去重，再修改本地投影 |
| 消息增量 | message_id + attempt_id + block_id + delta_index | 同一增量只追加一次 |
| Shell 输出 | process_id + stream + output_offset | 避免补发造成日志重复 |
| 用量 | usage_record_id | 不把重复 token.usage 累加成双倍费用 |

模型重试产生新的 attempt，失败前缀不与新 attempt 拼成一个完成回答；`message.completed` 指向实际生效的消息和摘要。旧输出保留失败或被替代状态。

`generation` 表示引导后目标代次，与 attempt 不同。`input.accepted` 只表示服务接收了输入，`input.applied` 才表示安全边界已采纳。旧代次已提交的操作仍需要记录实际结果，但不能继续派发旧任务或把迟到产物当作新目标成果。

## 典型生命周期

```mermaid
sequenceDiagram
    participant C as Client
    participant S as CoreService
    C->>S: POST session turns with idempotency key
    S-->>C: 202 run_id
    C->>S: GET events for run_id
    S-->>C: run.created / run.status
    S-->>C: phase.change / message.delta
    S-->>C: approval.request
    C->>S: GET approval and POST decision with versions and digest
    S-->>C: approval.resolved
    S-->>C: tool.execution / message.completed
    S-->>C: run.finished
```

`run.finished` 的最终状态可以是 succeeded、failed 或 cancelled。出现 `recovery.required` 表示副作用或持久状态需核对，不能直接认定失败重试安全。后台进程可能仍在清理，须以 Process/Run 当前状态为准。

`run.status` 的 `awaiting_children=true` 表示主运行正在等待后台子任务；其 RunStatus 仍为 `running`，这不是新增状态枚举，也不代表等待用户答复或任务已经完成。子任务的消息排队和送达继续按[异步任务接口](async-agent-tasks.md)判断。

## 可观察信息与兼容性

### 工具参数流与快照

`tool_call.delta` 表示模型正在生成工具调用。`message_id/block_id` 对应持久助手消息及工具内容块，外层 `invocation_id/attempt_id` 标明主调用、子调用及重试归属。`delta_index` 在同一 Attempt 的同一 block 内从 0 递增；原生片段可能合并，不能把事件数量当作 token 数量。

客户端按 `(attempt_id, block_id, delta_index)` 去重，默认把 `arguments_delta` 追加到参数文本；`arguments_reset=true` 时替换全文。原生块被改写时必须应用替换，不能把前后两份 JSON 拼在一起。工具 ID/名称尚未完整时，快照可先保留内容块和原始文本；身份补齐后的第一条事件包含此前完整参数前缀。

流式工具块以 `ContentBlock.text` 保存已提交的参数文本、`data=null`；它可能不是合法 JSON，不能用于执行。完成后同一 `block_id` 的 `data` 保存解析完成的参数，`text=null`，通过 `message.completed` 读回消息。失败/取消时保留部分文本。`source=stream` 来自原生流；没有可消费片段或完成回调先到时，服务从最终公开结果补齐 `source=final`，不虚构逐 token 输出。

此时 `operation_id=null`：参数展示不会建立副作用记录。实际派发、审批和操作身份仍以 `tool.execution` 及 Operation 为准。原生工具调用 ID 不能跨 Attempt 用作重试或去重身份。

断线恢复先读取 RunSnapshot（包括冻结分页），再从它的 `snapshot_cursor` 接收后续片段；将快照工具块的 `text` 作为已有前缀即可。游标仍位于当前提交头时，即使此前事件全部过期，也没有缺失待补事件，游标仍有效。只有需要补发的历史已被删除才返回 410。

### 其他公开信息

reasoning 只包含 Provider 实际公开的内容；没有该能力时事件缺省，不补造内部思维过程。上下文事件说明实际注入来源，不声称证明模型内部因果依赖。用量区分实际值、估算值和未知值，未知不能当零。

客户端应保留游标并跳过可忽略的新事件类型，不能因不认识展示性扩展就重复执行操作。影响业务的未知状态应重新读取资源并提示升级客户端。当前支持的全部事件形状以 `ServerEvent` 联合模型为准。



## 历史事件演进附录（rc.13 起）

> 下列内容保留当时事件设计与实施经过。rc.13 的变更接受、合入和放弃流程已随直接工作区模式退役，不能作为当前调用说明；后续仍适用的事件以本文现行部分、当前机器契约和源码为准。

changeset.changed 可由无 Run 的会话审核或后台 Job 产生，run_id 与 generation 允许 null；session_id 仍标明所属会话。payload 保留 changeset_id/version/digest/status，并可带 working_copy_id/file_count。按版本读回提案和文件分页，不能将旧事件中的审核状态套用到新提案。job.status 同步报告采集、合入和显式放弃后的结算任务。

2026-09-07 rc.14：只读文件工具发出 `tool.execution` 和持久 `message.completed`。无副作用的只读调用没有 Operation，`operation_id` 为 null；有副作用工具继续关联真实 Operation。Attempt 为 cancelled 的读取使用 failed 工具状态事件，详情可读取对应 Attempt。

I10b 增补：文件写工具登记 Operation 后发出真实 operation_id；登记前拒绝的调用仍可为 null。写入或写后快照结果不确定时工具事件为 unknown，Run 保留 recovery_required。成功目标文件通过工具结果关联到 Run 产物列表。

2026-09-08 rc.15：`phase.change` 增加可空 `intent` 和 `details`。意图阶段的结构化分类与 Provider 公开输出通过这两个字段读回，不作为普通助手消息发布；用量仍由真实模型 Attempt 和 `token.usage` 记录。阶段 skipped 必须带原因，`needs_verification=true` 表示待验证的决策，不能视为测试已通过。Run 快照的 PhaseSummary 保留相同字段和累计用量。

2026-09-08 rc.16：阶段 payload 增加 generation，与 iteration 分别表示目标代次和该代次中的检查/修复轮次。details.reports 附带快照、配置摘要、子调用、真实进程收据与 stale；新一轮验证不覆盖旧失败。原生结构化工具确认通过 message.completed 保存为实际公开工具消息，不制造 tool.execution/Operation。最终汇总保留用户对未完成项的实际答复。

2026-09-09 rc.26：新增 workflow.node。事件直接投影 LangGraph 原生 tasks；execute 与 complete 分别对应已保存结果和逻辑完成步骤，completed 不等于整条工作流已成功。根工作流和显式子图使用 graph_path/node_id 定位，工具包装 Agent 的内部模型步骤不冒充工作流节点。相同任务恢复时对同一状态去重，等待之后仍会产生实际完成事件。SSE 游标继续使用签名 cursor，不能将 event_id 当作 after。公开事件不附带节点原始输入或输出，状态内容经 debug/state 读取。

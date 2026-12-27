---
status: current
reviewed: 2026-12-19
---

# 字段索引 · 546 个模型

[English](api-models.md) · [接口指南](api-reference.zh-CN.md) · [OpenAPI 1.0.0-rc.188](../../../contracts/api/openapi/openapi.json)

点击展开。字段名、类型和约束键与机器契约一致，完整条件见 OpenAPI。

<details>
<summary>C · 51</summary>

## CoordinationMemory

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength: 1 |
| version | 否 | `number` | default: 1; minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| scope | 否 | `"user"` | default: "user" |
| scope_id | 是 | `string` | minLength: 1 |
| content | 是 | `string` |  |
| category | 是 | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| confidence | 是 | `number` | minimum: 0; maximum: 1 |
| source_ids | 是 | `Array<string>` |  |
| source_digest | 否 | `(string \| null)` |  |
| never_forget | 是 | `boolean` |  |
| status | 是 | `"active" \| "superseded" \| "expired"` |  |
| supersedes | 否 | `(string \| null)` |  |
| basis | 是 | `Schemas["CoordinationMemoryBasis"]` |  |
| source_available | 否 | `boolean` | default: true |

## CoordinationMemoryBasis

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength: 1 |
| input_id | 是 | `string` | minLength: 1 |
| input_revision | 是 | `number` | minimum: 1 |
| input_digest | 是 | `string` | minLength: 1 |
| start_offset | 是 | `number` | minimum: 0 |
| end_offset | 是 | `number` | minimum: 1 |
| strength | 是 | `"user_statement" \| "user_correction" \| "inferred_experience" \| "confirmed_experience"` |  |
| policy_revision | 否 | `(number \| null)` |  |
| report | 否 | `(Schemas["HyperReportReference"] \| null)` |  |

## CoordinationMemoryPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1 |
| items | 是 | `Array<Schemas["CoordinationMemory"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## CoordinationMemoryReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| supersedes | 否 | `(string \| null)` |  |

## CoordinationMemoryRevision

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1 |
| content | 是 | `string` | minLength: 1 |

## Cursor

绑定事件代次或分页快照和查询条件的不透明游标。

类型 `string`

## CheckpointRef

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| thread_id | 是 | `Schemas["Id"]` |  |
| checkpoint_ns | 是 | `string` |  |
| checkpoint_id | 是 | `Schemas["Id"]` |  |
| graph_version | 是 | `string` |  |
| config_digest | 是 | `Schemas["Digest"]` |  |

## ContentBlock

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"text" \| "image" \| "reasoning" \| "tool_call" \| "tool_result" \| "artifact"` |  |
| block_id | 否 | `Schemas["Id"]` |  |
| text | 否 | `(string \| null)` |  |
| artifact_id | 否 | `(Schemas["Id"] \| null)` |  |
| tool_call_id | 否 | `(Schemas["Id"] \| null)` |  |
| tool_name | 否 | `(string \| null)` |  |
| data | 否 | `Schemas["JsonValue"]` |  |

## Capabilities

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| api_version | 是 | `"v1"` |  |
| openapi_version | 否 | `"3.1.0"` |  |
| workflow_node_types | 是 | `Array<"agent" \| "branch" \| "approval" \| "mcp_tool" \| "subgraph">` |  |
| execution_backends | 是 | `Array<Schemas["ExecutionMode"]>` |  |
| pty | 是 | `false` |  |
| client_authentication | 是 | `"none"` |  |
| limits | 是 | `Schemas["Limits"]` |  |
| diagnostics | 否 | `Array<Schemas["Diagnostic"]>` |  |
| implemented_operations | 否 | `Array<string>` | 当前服务实现的操作标识，实际后端可用性另行判断。 |

## Checkpoint

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checkpoint_ref | 是 | `Schemas["CheckpointRef"]` |  |
| recoverable | 是 | `boolean` |  |
| reason | 否 | `(string \| null)` |  |
| superstep | 是 | `number` | minimum: 0 |
| protected_by | 是 | `Array<Schemas["Id"]>` | 持有资源的标识或保留的 retention:<reason> 标记。 |
| source_run_id | 是 | `Schemas["Id"]` |  |
| generation | 是 | `number` | minimum: 1 |
| saved_at | 否 | `(string \| null)` | 检查点写入时间。 |
| turn_number | 否 | `(number \| null)` |  |
| task_excerpt | 否 | `(string \| null)` | 当前会话中最初用户回合的限长摘录。 |
| position | 否 | `("context" \| "intent" \| "implementation" \| "coordination" \| "verification" \| "repair" \| "prepare_response" \| "response" \| "conclusion" \| "complete" \| "workflow" \| null)` | 保存执行时记录的位置。 |
| evidence_round | 否 | `(number \| null)` |  |
| outcome_counts | 否 | `{ [key: string]: number }` | 该检查点必需复核中记录的分项结论。 |
| changed_paths | 否 | `Array<string>` | 核验记录的工作区相对路径，最多四条。; maxItems: 4 |
| changed_path_count | 否 | `number` | minimum: 0 |
| recorded_nodes | 否 | `Array<string>` | 记录了结果的工作流节点名，最多四个。省略输入和输出。; maxItems: 4 |
| recorded_node_count | 否 | `number` | 该检查点有结果的不同工作流节点数。; minimum: 0 |

## CheckpointPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Checkpoint"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## CheckpointDetails

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | `string` |  |
| source_run_id | 是 | `string` |  |
| checkpoint_id | 是 | `string` |  |
| section | 是 | `"paths" \| "passed" \| "blocked" \| "failed"` |  |
| total | 是 | `number` | minimum: 0 |
| next_offset | 是 | `(number \| null)` |  |
| paths | 是 | `Array<string>` |  |
| items | 是 | `Array<Schemas["CheckpointCriterion"]>` |  |

## CheckpointCriterion

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| check | 是 | `string` |  |
| requirement | 是 | `(string \| null)` |  |
| evidence | 是 | `(string \| null)` |  |

## ChangeFile

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength: 1 |
| path | 是 | `string` |  |
| old_path | 否 | `(string \| null)` | default: null |
| kind | 是 | `"add" \| "modify" \| "delete" \| "rename" \| "binary"` |  |
| before_hash | 是 | `(string \| null)` |  |
| after_hash | 是 | `(string \| null)` |  |
| binary | 否 | `boolean` | default: false |
| before_state | 是 | `(Schemas["FileState"] \| null)` |  |
| after_state | 是 | `(Schemas["FileState"] \| null)` |  |
| dependency_file_ids | 否 | `Array<string>` |  |
| diff_artifact_id | 否 | `(string \| null)` | default: null |
| before_artifact_id | 否 | `(string \| null)` | default: null |
| after_artifact_id | 否 | `(string \| null)` | default: null |
| diff_omitted_reason | 否 | `("binary" \| "size_limit" \| "line_limit" \| "metadata_only" \| null)` | default: null |

## ChangeSet

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength: 1 |
| version | 否 | `number` | default: 1; minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| working_copy_id | 是 | `string` |  |
| base_snapshot_id | 是 | `string` |  |
| proposal_snapshot_id | 是 | `string` |  |
| digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| status | 是 | `"ready"` |  |
| file_count | 是 | `number` | minimum: 0 |

## ChangeSetCreate

默认使用当前滚动基线。refresh_target_base 显式捕获原始目录作为新基线，不写入项目文件，不能与 base_snapshot_id 同时使用。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| base_snapshot_id | 否 | `(string \| null)` | default: null |
| refresh_target_base | 否 | `boolean` | default: false |

## ChangeSetPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["ChangeSet"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## ChangeFilePage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["ChangeFile"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## CloudflareOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| account_id | 是 | `string` | pattern: "^[a-f0-9]{32}$" |

## CredentialKind

类型 `"provider_api_key" \| "mcp_token" \| "mcp_oauth" \| "search_api_key" \| "github_token"`

## CredentialCreate

类型 `(Schemas["KeyringCredentialCreate"] \| Schemas["EnvironmentCredentialCreate"])`

## Credential

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| source | 是 | `"system_keyring" \| "env"` |  |
| kind | 是 | `Schemas["CredentialKind"]` |  |
| label | 否 | `string` |  |
| env_var | 否 | `(string \| null)` |  |
| status | 是 | `"available" \| "system_keyring_unavailable" \| "env_missing" \| "unavailable" \| "revoked"` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## Context

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| session_id | 是 | `Schemas["Id"]` |  |
| invocation_id | 否 | `(Schemas["Id"] \| null)` |  |
| context_epoch | 是 | `number` | minimum: 0 |
| model_ref | 否 | `(string \| null)` |  |
| message_ids | 是 | `Array<Schemas["Id"]>` |  |
| memory_ids | 是 | `Array<Schemas["Id"]>` |  |
| skill_names | 是 | `Array<string>` |  |
| usage | 是 | `Schemas["Usage"]` |  |
| max_input_tokens | 是 | `(number \| null)` | 本次调用实际可用输入量。共享窗口已扣除预留输出。 |
| context_window_tokens | 否 | `(number \| null)` | 实际调用的共享上下文窗口。无法得知容量时为 null。 |
| max_output_tokens | 否 | `(number \| null)` | 实际调用的输出上限，包括摘要或意图识别采用的较小上限。 |
| reasoning_effort | 否 | `(string \| null)` | 本次请求的思考强度。null 表示使用默认值或来自旧记录，不能推断服务商内部行为。; default: null |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |
| attempt_id | 否 | `(Schemas["Id"] \| null)` |  |
| input_digest | 否 | `Schemas["Digest"]` |  |
| message_sources | 否 | `Array<Schemas["ContextSource"]>` |  |
| agent_sources | 否 | `Array<Schemas["ContextSource"]>` | 本次输入使用的冻结智能体版本及继承的内置来源版本。 |
| memory_sources | 否 | `Array<Schemas["ContextSource"]>` |  |
| skill_sources | 否 | `Array<Schemas["ContextSource"]>` | 实际注入该输入的冻结技能版本。; default: [] |
| instruction_sources | 否 | `Array<Schemas["ContextSource"]>` | 实际采用的 AGENTS.md 指令所在的不可变产物。; default: [] |
| estimated_input_tokens | 否 | `(number \| null)` | 本地消息 Token 估算，与服务商报告的用量分开。 |
| checkpoint_sources | 否 | `Array<Schemas["CheckpointRef"]>` | default: [] |
| kind | 否 | `"observed" \| "projection"` | 已观测的模型输入，或控制操作显式返回的未来投影。读取接口只返回实际记录。; default: "observed" |

## CompressionPreview

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| preview_id | 是 | `Schemas["Id"]` |  |
| context_version | 是 | `number` | minimum: 1 |
| source_message_ids | 是 | `Array<Schemas["Id"]>` |  |
| summary | 是 | `string` |  |
| tokens_before | 是 | `number` | minimum: 0 |
| tokens_after | 是 | `number` | minimum: 0 |
| usage | 否 | `Schemas["Usage"]` |  |
| expires_at | 是 | `string` | format: "date-time" |

## ContextCompression

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| action | 是 | `"preview" \| "apply"` |  |
| expected_context_version | 是 | `number` | minimum: 1 |
| preview_id | 否 | `Schemas["Id"]` |  |

## CompressionResult

类型 `({ "action": "preview"; "preview": Schemas["CompressionPreview"]; [key: string]: unknown } \| { "action": "apply"; "context": Schemas["Context"]; "effective_at"?: "next_turn" \| "next_model_call"; [key: string]: unknown })`

## ContextClear

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_context_version | 是 | `number` | minimum: 1 |

## ContextClearResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| context | 是 | `Schemas["Context"]` |  |
| effective_at | 是 | `"now" \| "next_turn"` |  |
| source_context_id | 是 | `Schemas["Id"]` |  |

## Command

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` |  |
| description | 是 | `string` |  |
| argument_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| available | 是 | `boolean` |  |

## CommandExecute

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `"model" \| "tree" \| "fork" \| "export" \| "clear" \| "help" \| "agents" \| "skills" \| "mcp" \| "permissions" \| "goal"` |  |
| args | 是 | `Schemas["JsonObject"]` |  |
| session_id | 否 | `(Schemas["Id"] \| null)` |  |
| expected_version | 否 | `number` | minimum: 1 |

## CommandResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"data" \| "run" \| "job" \| "preview"` |  |
| data | 是 | `Schemas["JsonValue"]` |  |
| resource_url | 是 | `(string \| null)` |  |

## CatalogItem

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `Schemas["Id"]` |  |
| name | 是 | `string` |  |
| description | 是 | `string` |  |
| qualified_name | 否 | `string` |  |
| available | 是 | `boolean` |  |
| source | 否 | `Schemas["ResourceSource"]` |  |
| diagnostics | 否 | `Array<Schemas["Diagnostic"]>` | 该发现条目的诊断信息。; default: [] |

## CommandPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Command"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## CatalogPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["CatalogItem"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## CheckpointEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checkpoint_ref | 是 | `Schemas["CheckpointRef"]` |  |
| superstep | 是 | `number` | minimum: 0 |

## CheckpointEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"checkpoint.confirmed"` |  |
| payload | 是 | `Schemas["CheckpointEventPayload"]` |  |

## ContextEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| context_id | 是 | `Schemas["Id"]` |  |
| version | 是 | `number` | minimum: 1 |
| source_message_ids | 否 | `Array<Schemas["Id"]>` |  |
| tokens_before | 否 | `(number \| null)` |  |
| tokens_after | 否 | `(number \| null)` |  |

## ContextEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"context.changed" \| "context.compressed"` |  |
| payload | 是 | `Schemas["ContextEventPayload"]` |  |

## ChangeSetEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| changeset_id | 是 | `Schemas["Id"]` |  |
| version | 是 | `number` | minimum: 1 |
| digest | 是 | `Schemas["Digest"]` |  |
| status | 是 | `string` |  |

## ChangeSetEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"changeset.changed"` |  |
| payload | 是 | `Schemas["ChangeSetEventPayload"]` |  |

## ConfigurationEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_ids | 否 | `Array<Schemas["Id"]>` | resource_kind 为 workspace_profile_checks 时一同检查的工作区。; minItems: 1; maxItems: 200; uniqueItems: true |
| resource_id | 是 | `Schemas["Id"]` |  |
| resource_kind | 是 | `string` |  |
| version | 是 | `number` | minimum: 1 |
| config_digest | 是 | `Schemas["Digest"]` |  |

## ConfigurationEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"configuration.changed"` |  |
| payload | 是 | `Schemas["ConfigurationEventPayload"]` |  |

## ContextSettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| automatic_compression | 否 | `boolean` | default: true |
| summary_model_ref | 否 | `(string \| null)` | default: null |
| tool_preview_chars | 否 | `number` | default: 2000; minimum: 1 |
| preview_ttl_seconds | 否 | `number` | default: 1800; minimum: 1 |

## ContextSource

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `Schemas["Id"]` |  |
| version | 是 | `number` | minimum: 1 |
| digest | 是 | `Schemas["Digest"]` |  |

## ChangeSetJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"changeset"` | default: "changeset" |
| changeset_id | 是 | `string` | minLength: 1 |

## CoverageRequirement

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `"input_types" \| "entity_identity" \| "relationship_integrity" \| "accepted_transition" \| "failure_recovery" \| "saved_backup_recovery" \| "independent_composition"` |  |
| requirement | 是 | `string` | minLength: 1; maxLength: 2048 |
| browser_required | 否 | `boolean` | default: false |
| inspection_allowed | 否 | `boolean` | default: false |

## CloudIdentityOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| mode | 是 | `"azure_cli" \| "azure_client_secret" \| "azure_managed_identity" \| "google_adc" \| "google_service_account" \| "aws_profile" \| "aws_keys" \| "databricks_profile" \| "databricks_oauth"` |  |
| sdk_runtime_ref | 否 | `(string \| null)` | default: null |
| tenant_id | 否 | `(string \| null)` | default: null |
| client_id | 否 | `(string \| null)` | default: null |
| profile | 否 | `(string \| null)` | default: null |
| config_path | 否 | `(string \| null)` | default: null |
| credentials_path | 否 | `(string \| null)` | default: null |
| scope | 否 | `(string \| null)` | default: null |
| authority | 否 | `(string \| null)` | default: null |

## ContextHistoryPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Context"]>` |  |
| next_version | 是 | `number` | minimum: 0 |
| has_more | 是 | `boolean` |  |

## CommandInput

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_paths | 否 | `Array<string>` | 命令快照所需的工作区相对文件或目录。整体检查可用点号。仅声明依赖，不扩大权限。; maxItems: 256 |
| command | 否 | `(string \| null)` | default: null |
| program | 否 | `(string \| null)` | default: null |
| argv | 否 | `Array<string>` | maxItems: 256 |
| cwd | 否 | `string` | default: "."; minLength: 1; maxLength: 4096 |
| shell | 否 | `"default" \| "powershell" \| "cmd" \| "bash" \| "sh"` | default: "default" |
| timeout_seconds | 否 | `(number \| null)` | default: null |

## ChangeTextPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| document_id | 是 | `string` |  |
| view | 是 | `"diff" \| "full" \| "before" \| "after"` |  |
| offset | 是 | `number` | minimum: 0 |
| total_rows | 是 | `number` | minimum: 0 |
| page_size | 是 | `number` | minimum: 0 |
| rows | 是 | `Array<Schemas["ChangeTextRow"]>` |  |
| comparison_status | 是 | `"ready" \| "pending" \| "unavailable"` |  |
| change_spans | 否 | `(Array<Array<number>> \| null)` | 可选的第一页变更索引。每项记录从零开始的显示偏移、删除和新增的行数及对应源代码行。; default: null |

## ChangeTextRow

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| number | 是 | `(number \| null)` |  |
| content | 是 | `string` |  |
| kind | 是 | `"normal" \| "added" \| "removed" \| "context"` |  |
| continuation | 否 | `boolean` | default: false |
| no_newline | 否 | `boolean` | default: false |


</details>

<details>
<summary>H · 156</summary>

## HyperContextSource

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| has_planning_passages | 否 | `boolean` | default: false |
| kind | 是 | `"user_input" \| "workspace_report" \| "delivery" \| "file_handoff" \| "requirement" \| "work_item" \| "memory"` |  |
| resource_id | 是 | `string` |  |
| version | 是 | `number` | minimum: 1 |
| digest | 是 | `string` |  |
| policy_revision | 是 | `number` | minimum: 1 |
| included | 是 | `boolean` |  |
| available | 否 | `boolean` | default: true |
| projection_digest | 否 | `(string \| null)` |  |
| label | 否 | `(string \| null)` |  |
| input_id | 否 | `(string \| null)` |  |
| input_revision | 否 | `(number \| null)` |  |
| input_digest | 否 | `(string \| null)` |  |
| start_offset | 否 | `(number \| null)` |  |
| end_offset | 否 | `(number \| null)` |  |
| report | 否 | `(Schemas["HyperReportReference"] \| null)` |  |
| retrieval_method | 否 | `("keyword" \| "semantic" \| null)` |  |

## HyperRestoreFile

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| path | 是 | `string` |  |
| backup | 是 | `(Schemas["HyperRestoreFileVersion"] \| null)` |  |
| last_known | 是 | `(Schemas["HyperRestoreFileVersion"] \| null)` |  |
| current_state | 否 | `("matches" \| "changed" \| "missing" \| "unavailable" \| null)` | default: null |

## HyperRestoreFileVersion

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| receipt_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |
| digest | 是 | `(string \| null)` |  |

## HyperRestoreFilePage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperRestoreFile"]>` |  |
| next_cursor | 否 | `(string \| null)` | default: null |

## HyperRestoreReview

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| database_epoch | 是 | `string` |  |
| restore_id | 是 | `string` |  |
| restored_at | 是 | `string` | format: "date-time" |
| review_digest | 是 | `(string \| null)` |  |
| comparison | 是 | `"matched" \| "original_unavailable" \| "different_lineage" \| "objective_unavailable" \| "legacy_report"` |  |
| eligibility | 是 | `"new_instruction_allowed" \| "stopped" \| "history_unavailable" \| "execution_recorded" \| "unknown_effects" \| "workspace_changed" \| "scope_changed" \| "requires_reconciliation" \| "dependency_review_required" \| "partially_readmitted" \| "readmitted"` |  |
| backup_intent | 是 | `("active" \| "paused" \| "stopped" \| null)` |  |
| last_known_intent | 是 | `("active" \| "paused" \| "stopped" \| null)` |  |
| backup_input_revision | 是 | `(number \| null)` |  |
| last_known_input_revision | 是 | `(number \| null)` |  |
| task_count | 是 | `number` | minimum: 0 |
| items | 否 | `Array<Schemas["HyperRestoreTaskReview"]>` |  |
| next_cursor | 否 | `(string \| null)` | default: null |

## HyperRestoreTaskReview

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| backup | 是 | `(Schemas["HyperRestoreTaskFacts"] \| null)` |  |
| last_known | 是 | `(Schemas["HyperRestoreTaskFacts"] \| null)` |  |
| reason | 是 | `"new_instruction_allowed" \| "stopped" \| "history_unavailable" \| "execution_recorded" \| "unknown_effects" \| "workspace_changed" \| "scope_changed" \| "requires_reconciliation" \| "dependency_review_required" \| "partially_readmitted" \| "readmitted"` |  |
| file_count | 否 | `number` | default: 0; minimum: 0 |
| permission_ceiling | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` | default: null |
| continued_input_id | 否 | `(string \| null)` | default: null |

## HyperRestoreTaskFacts

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| workspace_root | 是 | `string` |  |
| workspace_binding | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| workspace_available | 是 | `boolean` |  |
| outcome | 是 | `string` |  |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| management_state | 是 | `string` |  |
| dispatch_state | 是 | `string` |  |
| closure | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| scope_digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| session_id | 否 | `(string \| null)` | default: null |
| run_id | 否 | `(string \| null)` | default: null |
| run_status | 否 | `(string \| null)` | default: null |
| generation | 否 | `(number \| null)` | default: null |
| run_count | 是 | `number` | minimum: 0 |
| succeeded_operations | 是 | `number` | minimum: 0 |
| unsettled_operations | 是 | `number` | minimum: 0 |
| unsettled_operation_id | 否 | `(string \| null)` | default: null |
| published_files | 是 | `number` | minimum: 0 |
| execution_recorded | 是 | `boolean` |  |

## HyperResumeRequest

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| restore_review | 否 | `(Schemas["HyperRestoreDecision"] \| null)` | default: null |

## HyperRestoreDecision

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| restore_id | 是 | `string` | minLength: 1 |
| review_digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| remaining_instruction | 是 | `string` | minLength: 1 |
| task_id | 否 | `(string \| null)` | default: null |
| permission_level | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` | default: null |

## HyperMemoryRetrieval

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| provider_id | 是 | `string` |  |
| model | 是 | `string` |  |
| status | 是 | `"searched" \| "unavailable" \| "source_changed"` |  |
| indexed_items | 否 | `number` | default: 0; minimum: 0 |
| semantic_hits | 否 | `number` | default: 0; minimum: 0 |
| elapsed_ms | 否 | `number` | default: 0; minimum: 0 |
| usage | 否 | `Schemas["Usage"]` |  |

## HyperContextDecision

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| provider_id | 是 | `string` |  |
| endpoint_ref | 是 | `string` |  |
| id | 是 | `string` |  |
| decision_id | 是 | `string` |  |
| job_id | 是 | `string` |  |
| kind | 是 | `"planning" \| "report_review"` |  |
| model_ref | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| requirements_revision | 是 | `number` | minimum: 1 |
| control_epoch | 是 | `number` | minimum: 1 |
| context_epoch | 是 | `number` | minimum: 1 |
| source_count | 是 | `number` | minimum: 0 |
| prepared_at | 是 | `string` | format: "date-time" |

## HyperObjectiveContext

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| database_epoch | 是 | `string` |  |
| context_epoch | 是 | `number` | minimum: 1 |
| items | 是 | `Array<Schemas["HyperContextDecision"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperContextSources

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperContextSource"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperContextClearReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| context_epoch | 是 | `number` | minimum: 1 |
| restarted_decisions | 是 | `number` | minimum: 0 |

## HyperContextEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength: 1 |
| decision_id | 是 | `string` | minLength: 1 |
| context_epoch | 是 | `number` | minimum: 1 |

## HyperContextEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"hyper.context.recorded"` |  |
| payload | 是 | `Schemas["HyperContextEventPayload"]` |  |

## HyperEpochRequest

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |

## HyperExecutionPreferences

接收方的偏好，与授权和协调模型分别管理。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default: null |
| model_ref | 否 | `(string \| null)` |  |
| reasoning_effort | 否 | `(string \| null)` |  |
| permission_level | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | default: null |

## HyperInputDelivery

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| continue_from | 否 | `(Schemas["HyperReportReference"] \| null)` |  |
| work_item_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| outcome | 是 | `string` |  |
| session_id | 是 | `(string \| null)` |  |
| state | 是 | `"pending" \| "held" \| "delivered" \| "cancelled" \| "superseded"` |  |
| reason | 否 | `(string \| null)` |  |

## HyperInputPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperInputSummary"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperInputReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| input_id | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| version | 是 | `number` | minimum: 1 |

## HyperInputSubmit

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| reply_to | 否 | `(Schemas["HyperMessageQuote"] \| null)` | 可选的消息引用，服务端核对来源是否属于当前会话。 |
| interpretation | 否 | `("conversation" \| null)` |  |
| continue_from | 否 | `(Schemas["HyperReportReference"] \| null)` |  |
| file_handoffs | 否 | `Array<Schemas["HyperFileHandoff"]>` |  |
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| text | 是 | `string` | minLength: 1 |
| execution_settings | 否 | `(Schemas["HyperExecutionPreferences"] \| null)` |  |
| new_task_settings | 否 | `(Schemas["HyperExecutionPreferences"] \| null)` | 通过对话委派新目标时采用的设置。要求启用对话意图识别，与 execution_settings 互斥。 |

## HyperFileHandoff

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| producer_workspace_id | 是 | `string` | minLength: 1 |
| recipient_workspace_id | 是 | `string` | minLength: 1 |
| path | 是 | `string` | minLength: 1 |
| required_result | 否 | `(string \| null)` |  |

## HyperFileHandoffState

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| producer_workspace_id | 是 | `string` | minLength: 1 |
| recipient_workspace_id | 是 | `string` | minLength: 1 |
| path | 是 | `string` | minLength: 1 |
| required_result | 否 | `(string \| null)` | default: null |
| id | 是 | `string` | minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| status | 是 | `"active" \| "revoked" \| "review_required" \| "superseded"` |  |
| producer_name | 是 | `string` |  |
| recipient_name | 是 | `string` |  |

## HyperHandoffReference

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength: 1 |
| path | 是 | `string` | minLength: 1 |
| digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| publication_version | 是 | `number` | minimum: 1 |

## HyperHandoffFileSource

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` | minLength: 1 |
| session_id | 是 | `string` | minLength: 1 |
| run_id | 是 | `string` | minLength: 1 |
| generation | 是 | `number` | minimum: 1 |
| message_id | 是 | `string` | minLength: 1 |
| path | 是 | `string` | minLength: 1 |
| digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| revalidated | 是 | `boolean` |  |

## HyperProgressHighlight

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| outcome | 是 | `string` |  |
| activity | 是 | `string` |  |

## HyperProgressSnapshot

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| captured_at | 是 | `string` | format: "date-time" |
| plan_revision | 是 | `number` | minimum: 1 |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| closure | 是 | `"open" \| "completed"` |  |
| review_required | 是 | `boolean` |  |
| unassigned_required | 是 | `number` | minimum: 0 |
| activities | 是 | `{ [key: string]: number }` |  |
| highlights | 否 | `Array<Schemas["HyperProgressHighlight"]>` |  |
| delivery_id | 否 | `(string \| null)` |  |
| delivery_revision | 否 | `(number \| null)` |  |
| verified_count | 否 | `(number \| null)` |  |

## HyperReviewAdvice

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| summary | 是 | `string` | minLength: 1 |
| next_steps | 是 | `Array<string>` |  |
| source_numbers | 是 | `Array<number>` | minItems: 1 |

## HyperReportReference

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | 是 | `number` | minimum: 1 |
| digest | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| task_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |

## HyperWorkspaceReport

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_purpose | 否 | `(string \| null)` |  |
| id | 是 | `string` |  |
| kind | 是 | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | 是 | `number` | minimum: 1 |
| digest | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| task_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |
| summary | 是 | `string` |  |
| created_at | 是 | `string` | format: "date-time" |
| review_id | 否 | `(string \| null)` |  |

## HyperWorkspaceReportPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperWorkspaceReport"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperInquiryReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fallback | 否 | `(Schemas["HyperModelFallback"] \| null)` |  |
| responded_at | 否 | `(string \| null)` |  |
| dependency_changes | 否 | `Array<Schemas["HyperDependencyChange"]>` |  |
| assignments | 否 | `Array<Schemas["HyperAcceptanceAssignment"]>` |  |
| id | 是 | `string` |  |
| kind | 是 | `"status" \| "review"` |  |
| snapshot | 是 | `Schemas["HyperProgressSnapshot"]` |  |
| status | 是 | `"recorded" \| "queued" \| "running" \| "answered" \| "blocked" \| "superseded"` |  |
| model_ref | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| analysis | 否 | `(Schemas["HyperReviewAdvice"] \| null)` |  |
| sources | 否 | `Array<Schemas["HyperReportReference"]>` |  |

## HyperAcceptanceAssignment

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| requirement_id | 是 | `string` |  |
| text | 是 | `string` |  |
| owner_task_id | 是 | `string` |  |
| owner_outcome | 是 | `string` |  |
| owner_workspace_name | 是 | `string` |  |
| participant_task_ids | 是 | `Array<string>` |  |
| source_report_id | 是 | `string` |  |
| previous_owner | 否 | `(Schemas["HyperRequirementParticipant"] \| null)` |  |

## HyperDependencyChange

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| edge_id | 是 | `string` |  |
| rule_id | 是 | `string` |  |
| required_result | 是 | `string` |  |
| supplier | 是 | `Schemas["HyperRequirementParticipant"]` |  |
| recipient | 是 | `Schemas["HyperRequirementParticipant"]` |  |
| previous_supplier | 否 | `(Schemas["HyperRequirementParticipant"] \| null)` |  |
| previous_edge_id | 否 | `(string \| null)` |  |
| source_report_id | 是 | `string` |  |
| source_report | 否 | `(Schemas["HyperReportReference"] \| null)` |  |

## HyperReviewJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fallback | 否 | `(Schemas["HyperModelFallback"] \| null)` |  |
| memory_retrieval | 否 | `(Schemas["HyperMemoryRetrieval"] \| null)` |  |
| kind | 否 | `"hyper_review"` | default: "hyper_review" |
| objective_id | 是 | `string` | minLength: 1 |
| review_id | 是 | `string` | minLength: 1 |
| model_ref | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| usage | 否 | `Schemas["Usage"]` |  |

## HyperExperienceJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"hyper_experience"` | default: "hyper_experience" |
| report_id | 是 | `string` | minLength: 1 |
| proposed | 否 | `number` | default: 0; minimum: 0 |
| reason | 否 | `(string \| null)` | default: null |
| usage | 否 | `Schemas["Usage"]` |  |

## HyperInputSummary

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| reply_to | 否 | `(Schemas["HyperMessageQuote"] \| null)` |  |
| reporting | 否 | `(Schemas["HyperDeliveryReporting"] \| null)` | default: null |
| additional_targets_plan_revision | 否 | `(number \| null)` | 本条用户原始输入所扩展的活动计划。 |
| workspace_registrations | 否 | `Array<Schemas["HyperWorkspaceRegistrationState"]>` |  |
| profile_edit | 否 | `(Schemas["HyperProfileEdit"] \| null)` |  |
| inquiry | 否 | `(Schemas["HyperInquiryReceipt"] \| null)` |  |
| id | 是 | `string` |  |
| issuer_kind | 是 | `"user" \| "coordinator"` |  |
| text | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| delivery_state | 是 | `string` |  |
| deliveries | 否 | `Array<Schemas["HyperInputDelivery"]>` |  |
| setting_changes | 否 | `Array<Schemas["HyperTaskSettingsReceipt"]>` | 发送此消息时记录的工单配置决定。 |
| completions | 否 | `Array<Schemas["HyperFinalNotice"]>` |  |
| execution_settings | 是 | `(Schemas["HyperExecutionPreferences"] \| null)` |  |
| file_handoffs | 否 | `Array<Schemas["HyperFileHandoffState"]>` |  |
| created_at | 是 | `string` | format: "date-time" |
| planning | 否 | `(Schemas["HyperPlanningReceipt"] \| null)` |  |

## HyperConversationReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| conversation_id | 是 | `string` | minLength: 1 |
| turn_id | 是 | `string` | minLength: 1 |

## HyperConversationTurn

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| planning | 否 | `(Schemas["HyperPlanningReceipt"] \| null)` | 仅在请求摘要、摘要可用且在原目标中可见时返回。 |
| workspace_registrations | 否 | `Array<Schemas["HyperWorkspaceRegistrationState"]>` | 本次输入产生的目录操作，按创建顺序排列。 |
| reply_to | 否 | `(Schemas["HyperMessageQuote"] \| null)` |  |
| id | 是 | `string` | minLength: 1 |
| conversation_id | 是 | `string` | minLength: 1 |
| text | 是 | `string` |  |
| status | 是 | `"pending" \| "reply" \| "clarify" \| "delegated" \| "failed"` |  |
| created_at | 是 | `string` | format: "date-time" |
| responded_at | 否 | `(string \| null)` |  |
| reply | 否 | `(string \| null)` |  |
| model_ref | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| objective_id | 否 | `(string \| null)` |  |
| input_id | 否 | `(string \| null)` |  |
| activity | 否 | `("queued" \| "running" \| "cancelling" \| null)` |  |

## HyperMessageQuote

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | `string` | minLength: 1; maxLength: 256 |
| excerpt | 是 | `string` | minLength: 1; maxLength: 240 |
| objective_id | 否 | `(string \| null)` | 由服务端解析的来源目标。纯聊天消息省略。 |
| source_task_id | 否 | `(string \| null)` | 由服务端为进度汇报确定的工作区工单。 |

## HyperConversationTurnPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperConversationTurn"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperConversationInput

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| planning | 否 | `(Schemas["HyperPlanningReceipt"] \| null)` | 仅在请求摘要、摘要可用且在原目标中可见时返回。 |
| workspace_registrations | 否 | `Array<Schemas["HyperWorkspaceRegistrationState"]>` | 本次输入产生的目录操作，按创建顺序排列。 |
| id | 是 | `string` | minLength: 1 |
| objective_id | 是 | `string` | minLength: 1 |
| text | 是 | `string` |  |
| created_at | 是 | `string` | format: "date-time" |
| inquiry | 否 | `(Schemas["HyperInquiryReceipt"] \| null)` |  |

## HyperConversationInputPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperConversationInput"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperConversationJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"hyper_conversation"` | default: "hyper_conversation" |
| turn_id | 是 | `string` | minLength: 1 |
| model_ref | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| fallback | 否 | `(Schemas["HyperModelFallback"] \| null)` |  |
| usage | 否 | `Schemas["Usage"]` |  |

## HyperConversationEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| conversation_id | 是 | `string` | minLength: 1 |
| deleted | 否 | `boolean` | 会话及其目标均已退出协调时为真。 |

## HyperConversationEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"hyper.conversation.changed"` |  |
| payload | 是 | `Schemas["HyperConversationEventPayload"]` |  |

## HyperConversation

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| topic | 否 | `(string \| null)` | 当前主题的简短描述，启用 include_activity 时返回。 |
| unread | 否 | `(Array<Schemas["HyperUnreadMessages"]> \| null)` | 未读范围，最新在前。启用 include_activity 时返回。 |
| id | 是 | `string` |  |
| title | 是 | `string` |  |
| latest_objective_id | 是 | `(string \| null)` |  |
| objective_count | 是 | `number` | minimum: 0 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |

## HyperConversationRead

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| objective_id | 否 | `(string \| null)` |  |
| token | 是 | `string` | minLength: 1; maxLength: 128 |

## HyperUnreadMessages

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `(string \| null)` |  |
| message_id | 是 | `string` |  |
| revision | 是 | `number` | minimum: 1 |
| changed_at | 是 | `string` | format: "date-time" |
| token | 是 | `string` |  |

## HyperConversationPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperConversation"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperObjectiveDetail

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| synthesis | 否 | `(Schemas["HyperSynthesis"] \| null)` |  |
| conversation_id | 否 | `(string \| null)` |  |
| directory_status | 否 | `("queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "created" \| "registered" \| "reused" \| null)` |  |
| restore_id | 否 | `(string \| null)` |  |
| has_reviewed_tasks | 否 | `boolean` | default: false |
| id | 是 | `string` |  |
| title | 是 | `string` |  |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| closure | 是 | `string` |  |
| review_required | 是 | `boolean` |  |
| input_revision | 是 | `number` | minimum: 1 |
| requirements_revision | 是 | `number` | minimum: 1 |
| context_epoch | 是 | `number` | minimum: 1 |
| control_epoch | 是 | `number` | minimum: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| completion | 否 | `(Schemas["HyperFinalNotice"] \| null)` |  |
| unassigned_required | 是 | `number` | minimum: 0 |
| work_item_count | 是 | `number` | minimum: 0 |
| planning | 否 | `(Schemas["HyperPlanningReceipt"] \| null)` |  |

## HyperObjectivePage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperObjectiveSummary"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperObjectiveSummary

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| conversation_id | 否 | `(string \| null)` |  |
| directory_status | 否 | `("queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "created" \| "registered" \| "reused" \| null)` |  |
| id | 是 | `string` |  |
| title | 是 | `string` |  |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| closure | 是 | `string` |  |
| review_required | 是 | `boolean` |  |
| input_revision | 是 | `number` | minimum: 1 |
| requirements_revision | 是 | `number` | minimum: 1 |
| context_epoch | 是 | `number` | minimum: 1 |
| control_epoch | 是 | `number` | minimum: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |

## HyperModelPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 否 | `boolean` |  |
| dispatch_enabled | 否 | `boolean` |  |
| max_active_work_items | 否 | `number` | minimum: 1 |
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| coordinator_model_ref | 否 | `(string \| null)` |  |

## HyperSourceAssignment

将用户输入的精确原文与本计划的责任归属绑定。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_revision | 是 | `number` | minimum: 1 |
| quote | 是 | `string` | minLength: 1 |
| occurrence | 否 | `(number \| null)` |  |
| owner_index | 是 | `(number \| null)` |  |
| participant_indices | 是 | `Array<number>` |  |

## HyperRequirementParticipant

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| outcome | 是 | `string` |  |
| task_id | 是 | `(string \| null)` |  |
| workspace_id | 是 | `(string \| null)` |  |
| workspace_name | 是 | `(string \| null)` |  |

## HyperServiceVersion

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| handoff_id | 是 | `string` |  |
| producer_task_id | 是 | `string` |  |
| publication_id | 是 | `string` |  |
| publication_version | 是 | `number` | minimum: 1 |
| digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| path | 是 | `string` |  |
| receipt_id | 是 | `string` |  |
| upstream | 否 | `Array<Schemas["HyperSourceVersion"]>` |  |

## HyperServiceExchange

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| sequence | 是 | `number` | minimum: 1 |
| method | 是 | `"GET" \| "POST" \| "PUT" \| "PATCH"` |  |
| path_digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| request_digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| response_digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| status | 是 | `number` | minimum: 200; maximum: 599 |
| started_step | 是 | `number` | minimum: 0 |
| settled_step | 是 | `number` | minimum: 0 |

## HyperJointCheck

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| value_confirmed | 否 | `boolean` | default: false |
| resource_confirmed | 否 | `boolean` | default: false |
| requirement | 是 | `string` |  |
| browser_step | 是 | `number` | minimum: 0 |
| status | 是 | `"passed" \| "failed"` |  |
| write | 是 | `Schemas["HyperServiceExchange"]` |  |
| read | 是 | `Schemas["HyperServiceExchange"]` |  |

## HyperBrowserObservation

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `Schemas["HyperServiceVersion"]` |  |
| service_entry | 是 | `string` |  |
| page_digest | 是 | `(string \| null)` |  |
| mount | 是 | `string` |  |
| checks | 是 | `Array<Schemas["HyperJointCheck"]>` |  |

## HyperJointAttempt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |
| process_id | 是 | `string` |  |
| operation_id | 是 | `string` |  |
| snapshot_id | 是 | `string` |  |
| snapshot_digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| report_artifact_id | 是 | `string` |  |
| page_digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| source | 是 | `Schemas["HyperServiceVersion"]` |  |
| check | 是 | `Schemas["HyperJointCheck"]` |  |

## HyperJointAttemptPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperJointAttempt"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperFinalReport

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| process_id | 是 | `string` |  |
| artifact_id | 是 | `string` |  |

## HyperFinalNotice

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| synthesis | 否 | `(Schemas["HyperSynthesis"] \| null)` |  |
| reporting | 否 | `(Schemas["HyperDeliveryReporting"] \| null)` | default: null |
| id | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| requirements_revision | 是 | `number` | minimum: 1 |
| outcome_count | 是 | `number` | minimum: 1 |
| unverified_optional_count | 否 | `number` | default: 0; minimum: 0 |
| published_at | 是 | `string` | format: "date-time" |
| joint_reports | 否 | `Array<Schemas["HyperFinalReport"]>` |  |

## HyperSynthesis

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| assessment_digest | 否 | `(string \| null)` | default: null |
| requirements | 是 | `Array<string>` |  |
| status | 是 | `"awaiting_evidence" \| "reviewing" \| "blocked" \| "verified"` |  |
| reason | 否 | `(string \| null)` | default: null |
| summary | 否 | `(string \| null)` | default: null |
| next_steps | 否 | `Array<string>` |  |
| citations | 否 | `Array<Schemas["SynthesisCitation"]>` |  |
| workspace_assessments | 否 | `Array<Schemas["HyperSettledWorkspace"]>` |  |

## HyperSettledWorkspace

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| status | 是 | `"completed" \| "incomplete" \| "not_applicable" \| "failed" \| "cancelled" \| "unavailable"` |  |
| blocker | 否 | `(string \| null)` | default: null |
| result | 否 | `(Schemas["HyperProgressReportPreview"] \| null)` | default: null |

## HyperDeliveryReporting

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| synthesis | 否 | `Array<string>` |  |
| fields | 否 | `Array<"outcomes" \| "versions" \| "verification" \| "limitations">` |  |
| notes | 否 | `Array<string>` |  |

## HyperDeliveryOutcome

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| peer_evidence | 否 | `Array<Schemas["HyperWorkspaceEvidence"]>` | 其他工作区对这项具体要求的当前答复，每份均已单独核验。 |
| synthesis | 否 | `(Schemas["HyperSynthesis"] \| null)` |  |
| joint_check | 否 | `(Schemas["HyperJointCheck"] \| null)` |  |
| id | 是 | `string` |  |
| requirement | 是 | `string` |  |
| required | 否 | `boolean` | default: true |
| state | 是 | `"local_verified" \| "joint_verified" \| "evidence_stale" \| "review_required" \| "optional_not_delivered" \| "coordinator_verified"` |  |
| reply | 否 | `(Schemas["HyperReportReference"] \| null)` | default: null |
| check | 否 | `(string \| null)` | default: null |
| verification_summary | 否 | `(string \| null)` | default: null |
| source_citations_verified | 否 | `boolean` | default: false |
| snapshot_digest | 否 | `(string \| null)` | default: null |
| process_ids | 否 | `Array<string>` |  |
| file_version | 否 | `(Schemas["HyperSourceVersion"] \| null)` | default: null |

## HyperDeliveryOutcomePage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperDeliveryOutcome"]>` |  |
| next_cursor | 是 | `(string \| null)` |  |

## HyperSourceVersion

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| handoff_id | 是 | `string` |  |
| producer_task_id | 是 | `string` |  |
| publication_id | 是 | `string` |  |
| publication_version | 是 | `number` | minimum: 1 |
| digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| path | 是 | `string` |  |

## HyperRequirement

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| separate_acceptance | 否 | `boolean` | 列出的每个工作区都须独立验收这项要求。; default: false |
| peer_evidence | 否 | `Array<Schemas["HyperWorkspaceEvidence"]>` | 其他工作区的单独答复。仅在全部所需证据有效时提供。 |
| last_joint_attempt | 否 | `(Schemas["HyperJointAttempt"] \| null)` |  |
| id | 是 | `string` |  |
| source_input_id | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| start | 是 | `number` | minimum: 0 |
| end | 是 | `number` | minimum: 1 |
| text | 是 | `string` |  |
| required | 否 | `boolean` | default: true |
| owner_task_id | 是 | `(string \| null)` |  |
| participants | 是 | `Array<Schemas["HyperRequirementParticipant"]>` |  |
| state | 是 | `"unassigned" \| "awaiting_workspace" \| "awaiting_evidence" \| "joint_evidence_required" \| "local_verified" \| "joint_verified" \| "evidence_stale" \| "review_required" \| "replaced"` |  |
| replacement_input_id | 否 | `(string \| null)` |  |
| replacement_input_revision | 否 | `(number \| null)` |  |
| evidence | 否 | `(Schemas["HyperRequirementEvidence"] \| null)` |  |

## HyperRequirementPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperRequirement"]>` |  |
| next_cursor | 是 | `(string \| null)` |  |

## HyperRequirementEvidence

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 否 | `(string \| null)` | 按当前答复、版本和验收快照解析的所属会话。; default: null |
| summary_digest | 否 | `(string \| null)` | default: null |
| joint | 否 | `(Schemas["HyperJointAttempt"] \| null)` |  |
| task_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |
| snapshot_id | 是 | `string` |  |
| snapshot_digest | 是 | `string` |  |
| message_id | 是 | `string` |  |
| message_version | 是 | `number` | minimum: 1 |
| message_digest | 是 | `string` |  |
| check | 是 | `string` |  |
| process_ids | 是 | `Array<string>` |  |

## HyperPlan

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| summary | 是 | `string` | minLength: 1 |
| proposals | 是 | `Array<Schemas["HyperProposal"]>` | minItems: 1 |
| dependencies | 否 | `(Array<Schemas["HyperPlanDependency"]> \| null)` |  |
| source_assignments | 否 | `(Array<Schemas["HyperSourceAssignment"]> \| null)` |  |

## HyperProposal

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| outcome | 是 | `string` | minLength: 1 |
| workspace_reference | 是 | `(string \| null)` |  |

## HyperPlanningReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fallback | 否 | `(Schemas["HyperModelFallback"] \| null)` |  |
| responded_at | 否 | `(string \| null)` |  |
| input_revision | 是 | `number` | minimum: 1 |
| status | 是 | `"queued" \| "planning" \| "proposed" \| "blocked" \| "held" \| "cancelled" \| "superseded"` |  |
| job_id | 是 | `(string \| null)` |  |
| model_ref | 是 | `(string \| null)` |  |
| provider_name | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| plan | 否 | `(Schemas["HyperPlan"] \| null)` |  |
| summary | 否 | `(string \| null)` |  |

## HyperModelFallback

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| from_model_ref | 是 | `string` | minLength: 1 |
| model_ref | 是 | `string` | minLength: 1 |
| provider_id | 是 | `string` | minLength: 1 |
| provider_name | 否 | `(string \| null)` |  |
| endpoint_ref | 是 | `string` | minLength: 1 |
| reason | 是 | `string` | minLength: 1 |

## HyperCoordinationJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fallback | 否 | `(Schemas["HyperModelFallback"] \| null)` |  |
| history_window | 否 | `(Schemas["HyperPlanningWindow"] \| null)` |  |
| memory_retrieval | 否 | `(Schemas["HyperMemoryRetrieval"] \| null)` |  |
| kind | 否 | `"hyper_coordination"` | default: "hyper_coordination" |
| objective_id | 是 | `string` | minLength: 1 |
| input_revision | 是 | `number` | minimum: 1 |
| model_ref | 否 | `(string \| null)` |  |
| plan | 否 | `(Schemas["HyperPlan"] \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| source_refs | 否 | `Array<string>` |  |
| usage | 否 | `Schemas["Usage"]` |  |

## HyperState

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| coordinator_id | 否 | `"hyperagent"` | default: "hyperagent" |
| database_epoch | 是 | `string` |  |
| dispatch_enabled | 是 | `boolean` |  |
| enabled | 否 | `boolean` | default: true |
| max_active_work_items | 否 | `number` | default: 5; minimum: 1 |
| config_revision | 是 | `number` | minimum: 1 |
| coordinator_model_ref | 是 | `(string \| null)` |  |
| effective_model_ref | 是 | `(string \| null)` |  |
| model_source | 是 | `"explicit" \| "user_default"` |  |
| model_status | 是 | `"ready" \| "unconfigured" \| "unavailable"` |  |
| model_reason | 否 | `(string \| null)` |  |
| effective_from | 否 | `"next_accepted_coordination_job"` | default: "next_accepted_coordination_job" |
| startup_recovery | 否 | `(Schemas["StartupRecoveryProgress"] \| null)` | default: null |
| capacity | 否 | `(Schemas["HyperExecutionCapacity"] \| null)` | GET 返回实时值，写操作重放可能返回历史快照。 |

## HyperExecutionCapacity

所有目标和普通会话共享服务名额。受管排队预留只计一次。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| service_limit | 是 | `number` | minimum: 1 |
| managed_limit | 是 | `number` | 应用服务上限后，受管执行的实际限制。; minimum: 1 |
| foreground_active | 是 | `number` | minimum: 0 |
| managed_executing | 是 | `number` | 包含尚未结算且仍占用名额的工作。; minimum: 0 |
| managed_reserved | 是 | `number` | minimum: 0 |
| available | 是 | `number` | 同时满足两项上限时还可接收的受管工作量。; minimum: 0 |

## HyperDispatchEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength: 1 |
| task_id | 是 | `string` | minLength: 1 |
| state | 是 | `"leased" \| "released"` |  |

## HyperDispatchEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"hyper.dispatch.changed"` |  |
| payload | 是 | `Schemas["HyperDispatchEventPayload"]` |  |

## HyperObjectiveEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| intent | 否 | `"active" \| "paused" \| "stopped"` |  |

## HyperObjectiveEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"hyper.objective.changed"` |  |
| payload | 是 | `Schemas["HyperObjectiveEventPayload"]` |  |

## HyperInputEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| input_id | 是 | `string` | minLength: 1 |
| input_revision | 是 | `number` | minimum: 1 |

## HyperInputEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"hyper.input.changed"` |  |
| payload | 是 | `Schemas["HyperInputEventPayload"]` |  |

## HyperTargetAnswer

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| text | 是 | `string` | minLength: 1 |

## HyperWorkspaceRegistration

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1 |
| source_input_id | 是 | `Schemas["Id"]` |  |
| root_path | 是 | `string` | minLength: 1; maxLength: 32767 |
| base_path | 否 | `(string \| null)` |  |
| create_directory | 否 | `boolean` | default: false |

## HyperWorkspaceRegistrationState

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| root_path | 是 | `string` | minLength: 1 |
| status | 是 | `"queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "succeeded"` |  |
| job_id | 否 | `(Schemas["Id"] \| null)` |  |
| outcome | 否 | `("registered" \| "created" \| "reused" \| null)` |  |
| workspace_id | 否 | `(Schemas["Id"] \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| message | 否 | `(string \| null)` |  |

## HyperAdoptionCandidate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| session_id | 是 | `string` |  |
| session_title | 是 | `string` |  |
| development_id | 是 | `string` |  |
| goal | 是 | `string` |  |
| run_id | 是 | `string` |  |
| run_status | 否 | `"queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "paused" \| "succeeded"` | default: "succeeded" |
| source_version | 是 | `string` |  |

## HyperAdoptionPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperAdoptionCandidate"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperTaskAdoption

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| resolution_id | 是 | `string` | minLength: 1 |
| run_id | 是 | `string` | minLength: 1 |
| source_version | 是 | `string` | minLength: 1 |

## HyperTargetLookup

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| resolution_id | 是 | `string` | minLength: 1 |
| reference | 是 | `string` | minLength: 1 |

## HyperTargetPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperTargetResolution"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperTargetResolution

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source_input_revision | 否 | `(number \| null)` | 将该接收方加入既有计划的后续原始输入。 |
| id | 是 | `string` |  |
| version | 是 | `number` | minimum: 1 |
| objective_id | 是 | `string` |  |
| source_input_id | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| proposal_index | 是 | `number` | minimum: 0 |
| outcome | 是 | `string` |  |
| workspace_reference | 是 | `(string \| null)` |  |
| state | 是 | `"needs_reference" \| "needs_choice" \| "registered"` |  |
| candidates | 是 | `Array<Schemas["HyperWorkspaceSummary"]>` |  |
| workspace | 是 | `(Schemas["HyperWorkspaceSummary"] \| null)` |  |
| basis | 是 | `("id" \| "path" \| "alias" \| "user_choice" \| "native_task" \| "native_run" \| "existing_session" \| "binding" \| null)` |  |
| work_item_id | 是 | `(string \| null)` |  |
| answer_text | 是 | `(string \| null)` |  |
| existing_task_required | 否 | `boolean` | default: false |
| original_execution_ref | 否 | `(string \| null)` |  |
| instruction_received | 否 | `boolean` | default: false |
| adoption_run_id | 否 | `(string \| null)` |  |

## HyperPlanDependency

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| upstream_index | 是 | `number` | minimum: 0 |
| downstream_index | 是 | `number` | minimum: 0 |
| required_result | 是 | `string` | minLength: 1 |

## HyperPrerequisite

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| upstream_outcome | 是 | `string` |  |
| upstream_task_id | 是 | `(string \| null)` |  |
| required_result | 是 | `string` |  |
| state | 是 | `"awaiting_workspace" \| "awaiting_delivery" \| "available" \| "read" \| "review_required"` |  |
| handoff | 否 | `(Schemas["HyperHandoffReference"] \| null)` |  |

## HyperPrerequisitePage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperPrerequisite"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperPendingSubject

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| version | 是 | `number` | minimum: 1 |
| label | 否 | `(string \| null)` | default: null |

## HyperCheckSummary

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` |  |
| status | 是 | `"passed" \| "failed" \| "blocked" \| "skipped" \| "missing" \| "stale"` |  |
| required | 是 | `boolean` |  |

## HyperDeliveryReference

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | `string` |  |
| message_version | 是 | `number` | minimum: 1 |
| message_digest | 是 | `string` |  |
| verification_status | 是 | `"completed" \| "incomplete" \| "not_applicable"` |  |
| file_count | 是 | `number` | minimum: 0 |
| user_ended | 否 | `(boolean \| null)` | default: null |

## HyperTaskExecution

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default: null |
| has_unknown_operations | 否 | `boolean` | default: false |
| generation | 是 | `number` | minimum: 1 |
| run_status | 是 | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | default: null |
| reason | 否 | `(string \| null)` | default: null |
| development_status | 否 | `("open" \| "active" \| "waiting" \| "paused" \| "completed" \| "cancelled" \| "recovery_required" \| null)` | default: null |
| checkpoint_id | 否 | `(string \| null)` | default: null |
| verification_snapshot_id | 否 | `(string \| null)` | default: null |
| checks | 否 | `Array<Schemas["HyperCheckSummary"]>` |  |
| delivery | 否 | `(Schemas["HyperDeliveryReference"] \| null)` | default: null |
| delivery_gap | 否 | `("missing_receipt" \| "unverified_answer" \| null)` | default: null |
| questions | 否 | `Array<Schemas["HyperPendingSubject"]>` |  |
| approvals | 否 | `Array<Schemas["HyperPendingSubject"]>` |  |

## HyperExecutionResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| session_id | 是 | `string \| null` |  |
| status | 是 | `"completed" \| "failed" \| "incomplete"` |  |
| verification_status | 否 | `"completed" \| "incomplete" \| "not_applicable" \| null` | 原始工作区答复的核验状态。旧摘要或无回执时省略。 |
| verification_issue | 否 | `"failed" \| "blocked" \| "stale" \| null` | 工作区回复对应的必要检查未通过、受阻或已失效。会话不可见、原因不明或没有记录时省略。 |

## HyperNotification

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| objective_title | 是 | `string` |  |
| purpose | 是 | `"approval" \| "question" \| "workspace_choice" \| "blocked" \| "stage" \| "final" \| "workspace_report" \| "execution_summary" \| "milestone"` |  |
| subject_id | 是 | `string` |  |
| state | 是 | `"pending" \| "resolved" \| "recorded" \| "unavailable" \| "review_required"` |  |
| semantic_revision | 是 | `number` | minimum: 1 |
| read_revision | 是 | `number` | minimum: 0 |
| published_at | 是 | `string` | format: "date-time" |
| source_count | 是 | `number` | minimum: 0 |
| source | 否 | `(Schemas["HyperNotificationSource"] \| null)` |  |
| stage_previews | 否 | `Array<Schemas["HyperNotificationSource"]>` | 按需提供绑定到具体版本的会话摘录。; maxItems: 3 |
| execution_summary | 否 | `Array<Schemas["HyperExecutionResult"]>` | 普通工单的执行结果。正式验收另行跟踪。 |

## HyperNotificationMember

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| state | 是 | `"pending" \| "resolved" \| "recorded" \| "unavailable" \| "review_required"` |  |
| source | 否 | `(Schemas["HyperNotificationSource"] \| null)` |  |

## HyperNotificationPreferences

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| version | 是 | `number` | minimum: 1 |
| progress_in_conversation | 否 | `boolean` | default: false |
| stage_badge | 否 | `boolean` | default: true |

## HyperNotificationPreferencesPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| progress_in_conversation | 否 | `boolean` |  |
| stage_badge | 否 | `boolean` |  |

## HyperProgressReportPreview

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | 是 | `number` | minimum: 1 |
| digest | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| task_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |
| excerpt | 是 | `string` | maxLength: 180 |
| created_at | 是 | `string` | format: "date-time" |

## HyperLatestProgressReport

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| report | 是 | `(Schemas["HyperProgressReportPreview"] \| null)` |  |

## HyperNotificationPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperNotification"]>` |  |
| unread_count | 是 | `number` | minimum: 0 |
| event_position | 否 | `(Schemas["EventPosition"] \| null)` | 仅在 include_event_position 为真时返回。 |
| reminder_count | 否 | `(number \| null)` | 客户端请求按偏好过滤的提醒数时返回。 |
| next_cursor | 否 | `(string \| null)` |  |

## HyperNotificationRead

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| semantic_revision | 是 | `number` | minimum: 1 |

## HyperNotificationReadReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| notification_id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| read_revision | 是 | `number` | minimum: 1 |

## HyperNotificationSource

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"approval" \| "question" \| "message" \| "run" \| "target" \| "working_copy" \| "workspace_report"` |  |
| id | 是 | `string` |  |
| version | 是 | `number` | minimum: 1 |
| task_id | 否 | `(string \| null)` |  |
| workspace_id | 否 | `(string \| null)` |  |
| workspace_name | 否 | `(string \| null)` |  |
| session_id | 否 | `(string \| null)` |  |
| run_id | 否 | `(string \| null)` |  |
| generation | 否 | `(number \| null)` |  |
| label | 否 | `(string \| null)` |  |
| digest | 否 | `(string \| null)` |  |
| report_kind | 否 | `("result" \| "needs_decision" \| null)` |  |
| milestone | 否 | `("checking" \| "rechecking" \| "repairing" \| null)` |  |
| count | 否 | `(number \| null)` |  |

## HyperNotificationSources

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperNotificationMember"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperNotificationEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 否 | `string` | 通知发生变化时的数据库代次。旧事件可能省略。; minLength: 1; maxLength: 256 |
| objective_id | 是 | `string` | minLength: 1 |
| notification_id | 是 | `string` | minLength: 1 |
| semantic_revision | 是 | `number` | minimum: 1 |

## HyperNotificationEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"hyper.notification.published" \| "hyper.notification.changed"` |  |
| payload | 是 | `Schemas["HyperNotificationEventPayload"]` |  |

## HyperTaskEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 否 | `string` | 工作区发布的结果可能影响目录搜索和近期活动时提供。; minLength: 1 |
| objective_id | 是 | `string` | minLength: 1 |
| task_id | 是 | `string` | minLength: 1 |
| source_version | 是 | `number` | minimum: 1 |
| generation | 是 | `number` | minimum: 1 |
| run_status | 是 | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |

## HyperTaskEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"hyper.task.changed"` |  |
| payload | 是 | `Schemas["HyperTaskEventPayload"]` |  |

## HyperTaskControlRequest

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| objective_id | 否 | `(string \| null)` |  |
| session_id | 否 | `(string \| null)` |  |
| run_id | 否 | `(string \| null)` |  |

## HyperTaskControlReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| task_id | 是 | `string` |  |
| management_state | 是 | `"managed" \| "detached" \| "source_retired"` |  |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| control_epoch | 是 | `number` | minimum: 1 |
| version | 是 | `number` | minimum: 1 |

## HyperTaskPriorityPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| objective_id | 是 | `string` | minLength: 1 |
| priority | 是 | `"normal" \| "urgent"` |  |

## HyperTaskPriorityReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| task_id | 是 | `string` |  |
| priority | 是 | `"normal" \| "urgent"` |  |
| version | 是 | `number` | minimum: 1 |

## HyperTaskSettingsPatch

额外属性 `false` · 条件 allOf, anyOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| control_epoch | 是 | `number` | minimum: 1 |
| objective_control_epoch | 是 | `number` | minimum: 1 |
| expected_run_id | 否 | `(string \| null)` |  |
| model_ref | 否 | `(string \| null)` |  |
| reasoning_effort | 否 | `(string \| null)` |  |
| permission_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` |  |
| apply_mode | 否 | `"next_turn" \| "stop_then_restart"` | default: "next_turn" |

## HyperTaskSettingsReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| task_title | 否 | `(string \| null)` |  |
| objective_id | 是 | `string` |  |
| settings_revision | 是 | `number` | minimum: 1 |
| requested_settings | 是 | `Schemas["HyperExecutionPreferences"]` |  |
| model_effect | 是 | `"next_turn" \| "pending_restart" \| "unchanged"` |  |
| permission_effect | 是 | `"next_tool" \| "next_run" \| "unchanged"` |  |
| run_id | 否 | `(string \| null)` |  |

## HyperInstructionReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| source_input_id | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| message_id | 是 | `string` |  |
| message_version | 是 | `number` | minimum: 1 |
| message_digest | 是 | `string` |  |
| turn_id | 是 | `string` |  |
| text | 是 | `string` |  |
| status | 否 | `"delivered"` | default: "delivered" |
| delivered_at | 是 | `string` | format: "date-time" |
| source_excerpt | 否 | `(string \| null)` | 实际转交给本工单且已经核对的跟进内容。 |
| reply | 否 | `(Schemas["HyperInstructionReply"] \| null)` |  |

## HyperInstructionReply

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |
| message_id | 是 | `string` |  |
| message_version | 是 | `number` | minimum: 1 |
| message_digest | 是 | `string` |  |
| replied_at | 是 | `string` | format: "date-time" |
| excerpt | 是 | `string` | maxLength: 220 |
| summary | 否 | `(string \| null)` |  |

## HyperInstructionSource

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| input_id | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| database_epoch | 是 | `string` |  |

## HyperInstructionPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperInstructionReceipt"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperTaskDetail

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| created_at | 否 | `(string \| null)` |  |
| browser_report | 否 | `(Schemas["BrowserReportReference"] \| null)` |  |
| priority | 否 | `"normal" \| "urgent"` | default: "normal" |
| dependency_revision | 否 | `(number \| null)` |  |
| id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| outcome | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| state | 是 | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused"` |  |
| ready_since | 是 | `(string \| null)` |  |
| dependency_count | 是 | `number` | minimum: 0 |
| version | 是 | `number` | minimum: 1 |
| source_input_id | 是 | `string` |  |
| requirement_id | 是 | `string` |  |
| requested_settings | 是 | `Schemas["HyperExecutionPreferences"]` |  |
| session_id | 是 | `(string \| null)` |  |
| development_id | 是 | `(string \| null)` |  |
| closure | 是 | `string` |  |
| run_id | 否 | `(string \| null)` |  |
| dispatch_reason | 否 | `(string \| null)` |  |
| activity | 是 | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused" \| "queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "verifying_checkpoint" \| "checking_startup" \| "preparing_workspace" \| "waiting_capacity" \| "resume_waiting_capacity" \| "approved_waiting_capacity" \| "resume_queued" \| "run_paused" \| "stopping" \| "execution_finished" \| "execution_failed" \| "session_unavailable"` |  |
| execution | 否 | `(Schemas["HyperTaskExecution"] \| null)` | default: null |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| objective_intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| management_state | 是 | `"managed" \| "detached" \| "source_retired"` |  |
| control_epoch | 是 | `number` | minimum: 1 |
| run_permission | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| settings_revision | 是 | `number` | minimum: 1 |
| objective_control_epoch | 是 | `number` | minimum: 1 |
| current_model_ref | 否 | `(string \| null)` |  |
| current_reasoning_effort | 否 | `(string \| null)` |  |
| settings_source | 否 | `"original_instruction" \| "work_item"` | default: "original_instruction" |
| model_change_status | 否 | `("pending" \| "held" \| null)` |  |
| permission_ceiling | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |

## HyperTaskPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperTaskSummary"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperTaskSummary

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| created_at | 否 | `(string \| null)` |  |
| priority | 否 | `"normal" \| "urgent"` | default: "normal" |
| id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| outcome | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| state | 是 | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused"` |  |
| ready_since | 是 | `(string \| null)` |  |
| dependency_count | 是 | `number` | minimum: 0 |
| version | 是 | `number` | minimum: 1 |
| activity | 是 | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused" \| "queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "verifying_checkpoint" \| "checking_startup" \| "preparing_workspace" \| "waiting_capacity" \| "resume_waiting_capacity" \| "approved_waiting_capacity" \| "resume_queued" \| "run_paused" \| "stopping" \| "execution_finished" \| "execution_failed" \| "session_unavailable"` |  |

## HyperProfileEdit

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| workspace_version | 是 | `number` | minimum: 1 |
| action | 是 | `"add" \| "rename" \| "remove"` |  |
| alias | 是 | `string` |  |
| previous_alias | 否 | `(string \| null)` |  |

## HyperWorkspaceActivityRef

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"report" \| "delivery"` |  |
| version | 是 | `number` | minimum: 1 |
| digest | 是 | `string` |  |
| task_id | 是 | `string` |  |

## HyperWorkspaceActivity

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"report" \| "delivery"` |  |
| version | 是 | `number` | minimum: 1 |
| digest | 是 | `string` |  |
| task_id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |
| occurred_at | 是 | `string` | format: "date-time" |
| summary | 是 | `string` |  |

## HyperWorkspaceActivityPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperWorkspaceActivity"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperPurposeEvidence

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | 是 | `number` | minimum: 1 |
| digest | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| task_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |
| objective_id | 是 | `string` |  |
| reported_at | 是 | `string` | format: "date-time" |
| summary | 是 | `string` |  |

## HyperPurposeSuggestion

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| description | 是 | `string` |  |
| source | 是 | `Schemas["HyperPurposeEvidence"]` |  |

## HyperWorkspaceProfileReview

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checked_state | 否 | `("unverified" \| "verified" \| "stale" \| "review_needed" \| "conflicting" \| null)` |  |
| workspace_id | 是 | `string` |  |
| version | 是 | `number` | minimum: 1 |
| database_epoch | 是 | `string` |  |
| description | 是 | `string` |  |
| state | 是 | `"unverified" \| "verified" \| "stale" \| "review_needed" \| "conflicting"` |  |
| verified_source | 否 | `(Schemas["HyperPurposeEvidence"] \| null)` |  |
| checked_at | 否 | `(string \| null)` |  |
| suggestions | 是 | `Array<Schemas["HyperPurposeSuggestion"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperPurposeDecision

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| decision | 是 | `"accept" \| "ignore"` |  |
| source_id | 是 | `string` | minLength: 1 |
| source_version | 是 | `number` | minimum: 1 |
| source_digest | 是 | `string` | minLength: 1 |

## HyperPurposeDecisionReceipt

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| suggestion_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| version | 是 | `number` | minimum: 1 |
| decision | 是 | `"accept" \| "ignore"` |  |
| source_id | 是 | `string` |  |
| decided_at | 是 | `string` | format: "date-time" |

## HyperWorkspaceSummary

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| recent_match | 否 | `(Schemas["HyperWorkspaceActivityRef"] \| null)` |  |
| description | 否 | `string` | default: "" |
| aliases | 否 | `Array<string>` |  |
| binding_revision | 否 | `(number \| null)` |  |
| location_epoch | 否 | `number` | default: 1; minimum: 1 |
| id | 是 | `string` |  |
| version | 是 | `number` | minimum: 1 |
| name | 是 | `string` |  |
| root_path | 是 | `string` |  |

## HyperWorkspacePolicy

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| intake | 是 | `"inherit" \| "paused"` |  |
| workspace_id | 是 | `string` |  |
| version | 是 | `number` | minimum: 1 |

## HyperWorkspacePolicyPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| intake | 是 | `"inherit" \| "paused"` |  |

## HyperWorkspacePage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperWorkspaceSummary"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## HyperAgentSummary

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| session_title | 是 | `string` |  |
| updated_at | 是 | `string` | format: "date-time" |
| run_id | 是 | `(string \| null)` |  |
| run_status | 是 | `("queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required" \| null)` |  |

## HyperAgentPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["HyperAgentSummary"]>` |  |
| next_cursor | 否 | `(string \| null)` |  |

## Health

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| status | 是 | `"ok" \| "degraded" \| "unavailable"` |  |
| service_version | 是 | `string` |  |
| storage | 是 | `"ready" \| "unavailable"` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## HttpConnectionConfig

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| transport | 是 | `"streamable_http" \| "sse"` |  |
| url | 是 | `string` | format: "uri" |
| headers | 否 | `{ [key: string]: string }` |  |
| auth | 是 | `Schemas["McpAuthConfig"]` |  |

## HarnessPolicy

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| version | 否 | `1 \| 2 \| 3` | default: 1 |
| mode | 是 | `"standard" \| "sim"` |  |
| source | 是 | `"draft" \| "workspace" \| "user" \| "default"` |  |
| disabled | 否 | `Array<"sim_harness" \| "compact_prompts" \| "dynamic_tools" \| "working_context" \| "resource_feedback" \| "automatic_evidence_binding" \| "simplified_execution">` | default: [] |

## HyperPlanningRange

获准输入投影内的半开字符区间。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| start | 是 | `number` | minimum: 0 |
| end | 是 | `number` | minimum: 0 |

## HyperPlanningWindowSource

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_id | 是 | `string` | minLength: 1 |
| input_revision | 是 | `number` | minimum: 1 |
| projection_digest | 是 | `string` | minLength: 1 |
| read_ranges | 否 | `Array<Schemas["HyperPlanningRange"]>` |  |
| selected_ranges | 否 | `Array<Schemas["HyperPlanningRange"]>` |  |

## HyperPlanningWindow

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1 |
| context_epoch | 是 | `number` | minimum: 0 |
| sources | 是 | `Array<Schemas["HyperPlanningWindowSource"]>` |  |
| latest_sent_in_full | 否 | `boolean` | default: false |

## HyperContextPassage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| start | 是 | `number` | minimum: 0 |
| end | 是 | `number` | minimum: 0 |
| text | 是 | `string` |  |

## HyperContextInputPassages

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_id | 是 | `string` |  |
| input_revision | 是 | `number` | minimum: 1 |
| mode | 是 | `"full" \| "excerpts"` |  |
| original_differs | 否 | `boolean` | default: false |
| items | 是 | `Array<Schemas["HyperContextPassage"]>` |  |
| next_cursor | 否 | `string \| null` |  |

## HyperWorkspaceEvidence

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| joint | 否 | `(Schemas["HyperJointAttempt"] \| null)` | default: null |
| session_id | 是 | `string` |  |
| task_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` | minimum: 1 |
| snapshot_id | 是 | `string` |  |
| snapshot_digest | 是 | `string` |  |
| message_id | 是 | `string` |  |
| message_version | 是 | `number` | minimum: 1 |
| message_digest | 是 | `string` |  |
| check | 是 | `string` |  |
| summary_digest | 否 | `(string \| null)` | default: null |
| process_ids | 是 | `Array<string>` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |


</details>

<details>
<summary>S · 39</summary>

## SynthesisCitation

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `Schemas["HyperReportReference"]` |  |
| quote | 是 | `string` | minLength: 1 |
| claim_numbers | 否 | `Array<number>` |  |

## StartupRecoveryProgress

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| phase | 是 | `"checking" \| "completed"` |  |
| total | 是 | `number` | minimum: 0 |
| remaining | 是 | `number` | minimum: 0 |
| needs_review | 是 | `number` | minimum: 0 |

## Scope

类型 `"user" \| "workspace" \| "session"`

## SourceReference

类型 `({ "kind": "local"; "path": string } \| { "kind": "git"; "url": string; "ref"?: (string \| null) } \| { "kind": "artifact"; "artifact_id": Schemas["Id"] })`

## SearchSettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| provider | 否 | `"tavily" \| "brave"` | default: "tavily" |
| credential_ref | 否 | `(Schemas["Id"] \| null)` |  |
| enabled | 否 | `boolean` | default: true |

## ServiceSettings

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `"standard" \| "sim"` | default: "standard" |
| available_harness_modes | 否 | `Array<"standard" \| "sim">` |  |
| pipeline | 否 | `Schemas["PipelineSettings"]` |  |
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| limits | 是 | `Schemas["Limits"]` |  |
| search | 是 | `Schemas["SearchSettings"]` |  |
| memory | 是 | `Schemas["MemorySettings"]` |  |
| default_model_ref | 否 | `(string \| null)` | 回合、会话、智能体和工作区均未指定模型时采用的服务默认值。; default: null |
| allowed_origins | 是 | `Array<string>` |  |
| diagnostics | 否 | `Array<Schemas["Diagnostic"]>` |  |
| exports | 否 | `Schemas["ExportSettings"]` |  |
| working_copies | 否 | `Schemas["WorkingCopySettings"]` |  |
| forks | 否 | `Schemas["ForkSettings"]` | 服务级分支会话限制，仅用户配置可以设置。 |
| context | 否 | `Schemas["ContextSettings"]` |  |
| installations | 否 | `Schemas["InstallationSettings"]` |  |

## SettingsPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `"standard" \| "sim"` |  |
| pipeline | 否 | `Schemas["PipelineSettings"]` |  |
| limits | 否 | `Schemas["Limits"]` |  |
| search | 否 | `Schemas["SearchSettings"]` |  |
| memory | 否 | `Schemas["MemorySettings"]` |  |
| default_model_ref | 否 | `(string \| null)` | 省略保留默认值，null 清除后续回合的默认值。 |
| allowed_origins | 否 | `Array<string>` |  |
| exports | 否 | `Schemas["ExportSettings"]` |  |
| working_copies | 否 | `Schemas["WorkingCopySettings"]` |  |
| forks | 否 | `Schemas["ForkSettings"]` | 服务级分支会话限制，仅用户配置可以设置。 |
| context | 否 | `Schemas["ContextSettings"]` |  |
| installations | 否 | `Schemas["InstallationSettings"]` |  |

## Session

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| reasoning_effort | 否 | `string \| null` | 主模型的会话覆盖值。null 继承配置默认值，对新受理的运行生效。; default: null; pattern: "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "workspace_full" |
| id | 是 | `string` | minLength: 1 |
| version | 否 | `number` | default: 1; minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| deleted_at | 否 | `(string \| null)` | default: null |
| purged_at | 否 | `(string \| null)` | default: null |
| deletion_job_id | 否 | `(string \| null)` | default: null |
| workspace_id | 是 | `(string \| null)` |  |
| title | 是 | `string` |  |
| model_ref | 否 | `(string \| null)` | default: null |
| execution_mode | 是 | `"trusted_local" \| "isolated"` |  |
| parent_session_id | 否 | `(string \| null)` | default: null |
| working_copy_id | 否 | `(string \| null)` | default: null |
| active_run_id | 否 | `(string \| null)` | default: null |
| archived | 否 | `boolean` | default: false |
| context_epoch | 否 | `number` | default: 0; minimum: 0 |

## SessionActivityItem

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `string` |  |
| id | 是 | `string` |  |
| status | 是 | `string` |  |

## SessionActivity

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | `string` |  |
| can_delete | 是 | `boolean` |  |
| resources | 是 | `Array<Schemas["SessionActivityItem"]>` |  |

## SessionStop

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `number` | minimum: 1 |

## SessionFromMessage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default: null |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | 原子选择首个任务的验收策略，权限保持不变。; default: null |
| reasoning_effort | 否 | `string \| null` | 主模型的会话覆盖值，null 继承配置默认值。; default: null; pattern: "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "workspace_full" |
| workspace_id | 是 | `(string \| null)` |  |
| execution_mode | 是 | `"trusted_local" \| "isolated"` |  |
| input | 是 | `Schemas["UserInput"]` |  |
| model_ref | 否 | `(string \| null)` | default: null |

## SessionStarted

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session | 是 | `Schemas["Session"]` |  |
| run | 是 | `Schemas["RunAccepted"]` |  |
| title_job_id | 否 | `(string \| null)` | default: null |

## SessionPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 否 | `string` | 为空闲的无项目会话绑定工作区。不能修改既有绑定或冻结的运行配置，不允许 null。; minLength: 1 |
| reasoning_effort | 否 | `string \| null` | 省略保留会话偏好，null 恢复所选模型默认值。对新受理的运行生效。; pattern: "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | 立即用于本会话后续工具派发，包括活跃的委派任务。其他会话不受影响。 |
| title | 否 | `string` |  |
| model_ref | 否 | `(string \| null)` |  |
| archived | 否 | `boolean` |  |

## SessionTree

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| root_session_id | 是 | `string` | minLength: 1 |
| sessions | 是 | `Array<Schemas["Session"]>` |  |
| snapshot_cursor | 是 | `string` | minLength: 1 |

## SharePreview

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| preview_id | 是 | `Schemas["Id"]` |  |
| visibility | 是 | `"public" \| "secret"` | default: "public" |
| content_digest | 是 | `Schemas["Digest"]` |  |
| files | 是 | `Array<{ "name": string; "content": string; [key: string]: unknown }>` |  |
| excluded_artifact_ids | 是 | `Array<Schemas["Id"]>` |  |
| expires_at | 是 | `string` | format: "date-time" |
| description | 否 | `string` | default: "" |

## SharePreviewCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| visibility | 否 | `"public" \| "secret"` | default: "public" |
| description | 否 | `string` |  |
| options | 是 | `Schemas["ExportOptions"]` |  |

## ShareCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| preview_id | 是 | `Schemas["Id"]` |  |
| content_digest | 是 | `Schemas["Digest"]` |  |
| visibility | 否 | `"public" \| "secret"` | default: "public" |
| credential_ref | 是 | `Schemas["Id"]` |  |

## SessionPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Session"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## ShroudOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| agent_id | 是 | `string` | pattern: "^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$" |
| upstream_provider | 是 | `string` | pattern: "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$" |

## SkillDefinition

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength: 1; maxLength: 64; pattern: "^[a-z0-9]+(?:-[a-z0-9]+)*$" |
| description | 是 | `string` | minLength: 1; maxLength: 1024 |
| body | 是 | `string` |  |
| license | 否 | `string` |  |
| compatibility | 否 | `string` | minLength: 1; maxLength: 500 |
| metadata | 否 | `{ [key: string]: string }` |  |
| allowed_tools | 否 | `Array<string>` |  |
| when_to_use | 否 | `string` |  |

## Skill

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| definition | 是 | `Schemas["SkillDefinition"]` |  |
| source | 是 | `Schemas["ResourceSource"]` |  |
| enabled | 是 | `boolean` |  |
| resource_paths | 是 | `Array<string>` |  |
| overridden_sources | 否 | `Array<Schemas["ResourceSource"]>` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## SkillCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 是 | `Schemas["SkillDefinition"]` |  |
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| enabled | 否 | `boolean` | default: true |

## SkillPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 否 | `Schemas["SkillDefinition"]` |  |
| enabled | 否 | `boolean` |  |

## SkillValidation

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 是 | `Schemas["SkillDefinition"]` |  |
| directory_name | 否 | `string` |  |

## StdioConnectionConfig

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| transport | 是 | `"stdio"` |  |
| command | 是 | `string` | minLength: 1 |
| args | 否 | `Array<string>` |  |
| env | 否 | `{ [key: string]: string }` |  |
| cwd | 否 | `string` |  |
| execution_mode | 是 | `Schemas["ExecutionMode"]` |  |
| trusted_host | 否 | `boolean` | default: false |
| workspace_access | 否 | `"workspace_readonly" \| "workspace_full"` | 隔离 stdio 的挂载上限。可写挂载要求会话和智能体均有写权限。此字段不提供受信任宿主进程的操作系统级沙箱。; default: "workspace_readonly" |
| network_targets | 否 | `Array<Schemas["NetworkTarget"]>` | 隔离 stdio 已核准的出站目标。空列表表示没有出站代理。; default: []; maxItems: 64 |

## SkillPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Skill"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## SubgraphNode

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"subgraph"` |  |
| input_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| bindings | 是 | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | 否 | `Schemas["Permission"]` |  |
| timeout_seconds | 否 | `number` | minimum: 1 |
| on_error | 否 | `Schemas["ErrorPolicy"]` |  |
| state_writes | 否 | `Schemas["JsonObject"]` |  |
| workflow_ref | 是 | `string` | minLength: 1 |
| workflow_digest | 是 | `Schemas["Digest"]` |  |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |

## SubagentEventPayload

类型 `({ "kind": "invocation"; "invocation_id": Schemas["Id"]; "parent_invocation_id": (Schemas["Id"] \| null); "agent_name": (string \| null); "status": Schemas["RunStatus"]; "summary": (string \| null); "context_url": string } \| { "kind": "task"; "action": "cancel_requested"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "status": "queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"; "revision": number } \| ({ "kind": "message"; "action": "message_queued" \| "message_delivered"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "message_id": (Schemas["Id"] \| null); "message_cursor": number }))`

## SubagentInvocationEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"invocation"` |  |
| invocation_id | 是 | `Schemas["Id"]` |  |
| parent_invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| agent_name | 是 | `(string \| null)` |  |
| status | 是 | `Schemas["RunStatus"]` |  |
| summary | 是 | `(string \| null)` |  |
| context_url | 是 | `string` | format: "uri-reference" |

## SubagentTaskEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"task"` |  |
| action | 是 | `"cancel_requested"` |  |
| task_id | 是 | `Schemas["Id"]` |  |
| development_id | 是 | `Schemas["Id"]` |  |
| status | 是 | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` |  |
| revision | 是 | `number` | minimum: 1 |

## SubagentMessageEventPayload

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"message"` |  |
| action | 是 | `"message_queued" \| "message_delivered"` |  |
| task_id | 是 | `Schemas["Id"]` |  |
| development_id | 是 | `Schemas["Id"]` |  |
| message_id | 是 | `(Schemas["Id"] \| null)` | 单独排队的消息 ID，累计送达确认取 null。 |
| message_cursor | 是 | `number` | 排队消息序号或持久检查点的累计送达游标。; minimum: 1 |

## SubagentEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"subagent.event"` |  |
| payload | 是 | `Schemas["SubagentEventPayload"]` |  |

## ServerEvent

SSE 帧内的一条 JSON 对象。传输格式为 text/event-stream。

类型 `(Schemas["HyperContextEvent"] \| Schemas["HyperDispatchEvent"] \| Schemas["HyperObjectiveEvent"] \| Schemas["HyperInputEvent"] \| Schemas["HyperConversationEvent"] \| Schemas["HyperTaskEvent"] \| Schemas["HyperNotificationEvent"] \| Schemas["RunEvent"] \| Schemas["AttemptEvent"] \| Schemas["MessageDeltaEvent"] \| Schemas["MessageCompletedEvent"] \| Schemas["MessageFailedEvent"] \| Schemas["ToolCallDeltaEvent"] \| Schemas["ToolExecutionEvent"] \| Schemas["SubagentEvent"] \| Schemas["PhaseEvent"] \| Schemas["ApprovalEvent"] \| Schemas["InputRequestEvent"] \| Schemas["InputProgressEvent"] \| Schemas["CheckpointEvent"] \| Schemas["RecoveryEvent"] \| Schemas["RunRecoveryChangedEvent"] \| Schemas["UsageEvent"] \| Schemas["ContextEvent"] \| Schemas["MemoryEvent"] \| Schemas["ChangeSetEvent"] \| Schemas["ArtifactEvent"] \| Schemas["JobEvent"] \| Schemas["ProcessStatusEvent"] \| Schemas["ProcessOutputEvent"] \| Schemas["McpStatusEvent"] \| Schemas["ConfigurationEvent"] \| Schemas["WorkflowNodeEvent"] \| Schemas["FileChangeEvent"])`

## ShareJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"share"` |  |
| gist_id | 是 | `string` |  |
| gist_url | 是 | `string` | format: "uri" |
| visibility | 是 | `"public" \| "secret"` |  |

## SessionTitleJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"session_title"` | default: "session_title" |
| session_id | 是 | `string` | minLength: 1 |
| title | 是 | `string` |  |
| applied | 否 | `boolean` | default: false |
| usage | 否 | `Schemas["Usage"]` |  |

## SpendGuardOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| model_ref | 是 | `string` | minLength: 1 |
| tenant_id | 是 | `string` | minLength: 1 |
| socket_path | 是 | `string` | minLength: 1 |
| budget_id | 是 | `string` | minLength: 1 |
| window_instance_id | 是 | `string` | minLength: 1 |
| unit | 是 | `{ [key: string]: Schemas["JsonValue"] }` |  |
| pricing | 是 | `{ [key: string]: Schemas["JsonValue"] }` |  |
| claim_amount_atomic | 是 | `string` | pattern: "^[1-9][0-9]{0,29}$" |

## SessionDeleteJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"session_delete"` | default: "session_delete" |
| session_id | 是 | `string` | minLength: 1 |
| deleted_messages | 否 | `number` | default: 0; minimum: 0 |
| retained_shared_messages | 否 | `number` | default: 0; minimum: 0 |
| deleted_artifacts | 否 | `number` | default: 0; minimum: 0 |
| deleted_snapshots | 否 | `number` | default: 0; minimum: 0 |
| deleted_blobs | 否 | `number` | default: 0; minimum: 0 |
| deleted_working_copies | 否 | `number` | default: 0; minimum: 0 |

## SessionContextWindow

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | `string` |  |
| run_id | 否 | `(string \| null)` | default: null |
| context_epoch | 是 | `number` | minimum: 0 |
| context_version | 是 | `number` | minimum: 0 |
| status | 是 | `"ready" \| "unavailable"` |  |
| model_ref | 否 | `(string \| null)` | default: null |
| estimated_input_tokens | 否 | `(number \| null)` | default: null |
| conversation_tokens | 否 | `(number \| null)` | default: null |
| system_tokens | 否 | `(number \| null)` | default: null |
| tool_tokens | 否 | `(number \| null)` | default: null |
| context_window_tokens | 否 | `(number \| null)` | default: null |
| output_reserve_tokens | 否 | `(number \| null)` | default: null |
| input_capacity_tokens | 否 | `(number \| null)` | default: null |
| compression_threshold_tokens | 否 | `(number \| null)` | default: null |
| error_margin_tokens | 否 | `(number \| null)` | default: null |
| expected_growth_tokens | 否 | `(number \| null)` | default: null |
| compaction_recommended | 否 | `boolean` | default: false |
| context_window_kind | 否 | `"shared" \| "input"` | default: "shared" |
| remaining_tokens | 否 | `(number \| null)` | default: null |
| automatic_compression | 是 | `boolean` |  |
| overhead_observed | 否 | `boolean` | default: false |
| diagnostics | 否 | `Array<Schemas["Diagnostic"]>` |  |


</details>

<details>
<summary>A · 39</summary>

## ApprovalContinuationJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"approval_continuation"` | default: "approval_continuation" |
| run_id | 是 | `string` | minLength: 1 |
| generation | 是 | `number` | minimum: 1 |
| checkpoint_id | 是 | `string` | minLength: 1 |
| approval_id | 是 | `string` | minLength: 1 |
| approval_version | 是 | `number` | minimum: 1 |

## ArtifactRef

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| artifact_id | 是 | `Schemas["Id"]` |  |
| digest | 否 | `(Schemas["Digest"] \| null)` |  |
| media_type | 否 | `string` |  |
| byte_length | 否 | `number` | minimum: 0 |

## Attempt

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| output_performance | 否 | `(Schemas["ModelOutputPerformance"] \| null)` | 本地最终模型计时与输出测量。未观测时为 null。 |
| model_ref | 否 | `(string \| null)` | 本次尝试配置的模型。非模型尝试或无元数据时为 null。 |
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| run_id | 是 | `Schemas["Id"]` |  |
| invocation_id | 否 | `(Schemas["Id"] \| null)` |  |
| parent_attempt_id | 否 | `(Schemas["Id"] \| null)` |  |
| kind | 是 | `"graph" \| "model" \| "tool"` |  |
| attempt_number | 是 | `number` | minimum: 1 |
| status | 是 | `"running" \| "succeeded" \| "failed" \| "cancelled"` |  |
| error | 否 | `(Schemas["Diagnostic"] \| null)` |  |

## Artifact

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| digest | 是 | `Schemas["Digest"]` |  |
| media_type | 是 | `string` |  |
| byte_length | 是 | `number` | minimum: 0 |
| filename | 否 | `(string \| null)` |  |
| status | 是 | `"preparing" \| "ready" \| "unavailable"` |  |
| content_url | 是 | `string` | format: "uri-reference" |
| origin | 是 | `Schemas["JsonObject"]` | 外部文件产物记录 operation_id、run_id 和前后阶段 file_stage，上传核对后的正式产物另有 reconciled_from。快照产物记录 snapshot_id 和 run_id，新记录还用 snapshot_role 区分清单与文件。可选元数据不改变内容摘要。 |

## ArtifactUpload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| file | 是 | `string` | format: "binary" |
| purpose | 否 | `"message" \| "import" \| "evidence"` | default: "message" |
| session_id | 否 | `Schemas["Id"]` |  |
| filename | 否 | `string` |  |

## AttemptPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Attempt"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## ArtifactPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Artifact"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## Approval

额外属性 `true` · 条件 oneOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| continuation_job_id | 否 | `(string \| null)` | 继续执行前验证原检查点的持久作业。 |
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| operation_id | 是 | `Schemas["Id"]` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 否 | `(number \| null)` |  |
| interrupt_ref | 否 | `(string \| null)` |  |
| request_version | 是 | `number` | minimum: 1 |
| action_digest | 是 | `Schemas["Digest"]` |  |
| normalized_action | 是 | `Schemas["JsonObject"]` |  |
| target | 是 | `Schemas["JsonObject"]` |  |
| high_risk | 是 | `boolean` |  |
| allowed_decisions | 是 | `Array<"approve" \| "reject" \| "edit">` |  |
| allowed_grant_scopes | 是 | `Array<"none" \| "session" \| "workspace" \| "user">` |  |
| status | 是 | `"pending" \| "approved" \| "rejected" \| "superseded" \| "expired"` |  |
| expires_at | 是 | `(string \| null)` |  |
| editable_tool_name | 否 | `string \| null` | 固定工具名称。编辑时不能替换工具。 |
| editable_args | 否 | `{ [key: string]: unknown } \| null` | 完整可编辑参数，仅在允许编辑时提供。 |
| argument_schema | 否 | `{ [key: string]: unknown } \| null` | edited_args 的冻结 JSON Schema。运行时校验和权限检查仍然生效。 |
| edited_from_approval_id | 否 | `string \| null` | 本次编辑链的上一个审批。 |

## ApprovalDecision

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `number` | minimum: 1 |
| decision | 是 | `"approve" \| "reject" \| "edit"` |  |
| action_digest | 是 | `Schemas["Digest"]` |  |
| edited_args | 否 | `(Schemas["JsonObject"] \| null)` |  |
| grant_scope | 否 | `"none" \| "session" \| "workspace" \| "user"` | default: "none" |

## ApprovalDecisionResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| approval | 是 | `Schemas["Approval"]` |  |
| grant_id | 是 | `(Schemas["Id"] \| null)` |  |
| new_approval_id | 是 | `(Schemas["Id"] \| null)` |  |
| resume_queued | 是 | `boolean` |  |

## ApprovalPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Approval"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## AgentDefinition

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength: 1 |
| type | 是 | `"main" \| "sub"` |  |
| description | 否 | `string` | default: "" |
| extends | 否 | `"builtin"` |  |
| system_prompt | 否 | `string` | default: "" |
| model_ref | 否 | `(string \| null)` | default: null |
| tools | 否 | `Array<string>` | uniqueItems: true |
| skills | 否 | `Array<string>` | uniqueItems: true |
| delegation | 否 | `Schemas["DelegationPolicy"]` |  |
| permission | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "workspace_full" |

## Agent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| definition | 是 | `Schemas["AgentDefinition"]` |  |
| source | 是 | `Schemas["ResourceSource"]` |  |
| enabled | 是 | `boolean` |  |
| effective_tools | 是 | `Array<string>` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## AgentCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 是 | `Schemas["AgentDefinition"]` |  |
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| enabled | 否 | `boolean` | default: true |

## AgentPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 否 | `Schemas["AgentDefinition"]` |  |
| enabled | 否 | `boolean` |  |

## AzureOpenAIOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| api_version | 是 | `string` | pattern: "^\\d{4}-\\d{2}-\\d{2}(?:-preview)?$" |

## AuthorizationCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scopes | 否 | `Array<string>` | maxItems: 100 |
| session_id | 否 | `(Schemas["Id"] \| null)` |  |

## Authorization

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| server_id | 是 | `Schemas["Id"]` |  |
| status | 是 | `"pending" \| "authorized" \| "denied" \| "failed" \| "expired"` |  |
| authorization_url | 是 | `(string \| null)` |  |
| expires_at | 是 | `string` | format: "date-time" |
| credential_ref | 是 | `(Schemas["Id"] \| null)` |  |
| callback_url | 是 | `string` | 该服务的固定回环回调地址，单次使用的状态值标识本次事务。; format: "uri" |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## AgentPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Agent"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## AgentNode

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"agent"` |  |
| input_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| bindings | 是 | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | 否 | `Schemas["Permission"]` |  |
| timeout_seconds | 否 | `number` | minimum: 1 |
| on_error | 否 | `Schemas["ErrorPolicy"]` |  |
| state_writes | 否 | `Schemas["JsonObject"]` |  |
| agent_ref | 是 | `string` | minLength: 1 |
| model_ref | 是 | `(string \| null)` |  |
| tools | 是 | `Array<string>` |  |
| prompt | 否 | `string` |  |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |
| write_scope | 否 | `Schemas["AgentWriteScope"]` |  |

## ApprovalNode

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"approval"` |  |
| input_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| bindings | 是 | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | 否 | `Schemas["Permission"]` |  |
| timeout_seconds | 否 | `number` | minimum: 1 |
| on_error | 否 | `Schemas["ErrorPolicy"]` |  |
| state_writes | 否 | `Schemas["JsonObject"]` |  |
| prompt | 是 | `string` | minLength: 1 |
| decision_field | 是 | `string` | minLength: 1 |
| on_reject | 否 | `"terminate" \| "pause"` | default: "terminate" |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |

## AttemptEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| model_ref | 否 | `(string \| null)` | 本次尝试配置的模型。非模型尝试或无元数据时为 null。 |
| attempt_id | 是 | `Schemas["Id"]` |  |
| kind | 是 | `"graph" \| "model" \| "tool"` |  |
| attempt_number | 是 | `number` | minimum: 1 |
| status | 是 | `"running" \| "succeeded" \| "failed" \| "cancelled"` |  |
| supersedes_attempt_id | 否 | `(Schemas["Id"] \| null)` |  |

## AttemptEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"attempt.started" \| "attempt.finished"` |  |
| payload | 是 | `Schemas["AttemptEventPayload"]` |  |

## ApprovalEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| approval_id | 是 | `Schemas["Id"]` |  |
| request_version | 是 | `number` | minimum: 1 |
| operation_id | 是 | `Schemas["Id"]` |  |
| action_digest | 是 | `Schemas["Digest"]` |  |
| status | 是 | `"pending" \| "approved" \| "rejected" \| "superseded" \| "expired"` |  |

## ApprovalEvent

额外属性 `true` · 条件 oneOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"approval.request" \| "approval.resolved"` |  |
| payload | 是 | `Schemas["ApprovalEventPayload"]` |  |

## ArtifactEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| artifact_id | 是 | `Schemas["Id"]` |  |
| digest | 是 | `Schemas["Digest"]` |  |
| media_type | 是 | `string` |  |
| byte_length | 是 | `number` | minimum: 0 |

## ArtifactEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"artifact.created"` |  |
| payload | 是 | `Schemas["ArtifactEventPayload"]` |  |

## AssertionReference

额外属性 `false` · 条件 anyOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| process_id | 是 | `string` | minLength: 1; maxLength: 256 |
| browser_step | 否 | `(number \| null)` | run_browser 调用数组中从零开始的真实 browser_verify_* 断言索引。脚本求值、快照或截图不作断言。已有有效步骤可复用。; default: null |
| test_path | 否 | `(string \| null)` | 命令回执输入快照中实际执行的测试源文件。; default: null |
| test_name | 否 | `(string \| null)` | 源文件中精确的测试或断言名称。须核对真实输出，单看退出码不足以确认已执行。; default: null |

## AcceptanceEvidence

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| coverage_id | 否 | `("input_types" \| "entity_identity" \| "relationship_integrity" \| "accepted_transition" \| "failure_recovery" \| "saved_backup_recovery" \| "independent_composition" \| null)` | default: null |
| scenario | 否 | `(Schemas["BehaviorScenario"] \| null)` | default: null |
| evidence_kind | 否 | `"execution" \| "inspection"` | 检查方式仅用于源码或文档观察。行为结果需执行。允许不适用时仍须给出实际检查的路径和依据。; default: "execution" |
| criterion_id | 否 | `(string \| null)` | 沿用服务签发的 Goal 条件标识及原始要求。; default: null |
| failure_origin | 否 | `("product" \| "test_harness" \| null)` | 仅失败项使用。product 表示产品行为有缺陷，test_harness 表示测试数据、选择器或探针有误。证据中说明具体原因。未知来源按保守修复处理，纠正的证据仍须独立核对。; default: null |
| obligation_id | 否 | `(string \| null)` | 核对已有测试变更时沿用服务提供的回归义务 ID。说明移除或停用的行为与替代断言，并引用测试路径和实际回执。; default: null |
| requirement | 是 | `string` | minLength: 1; maxLength: 2048 |
| status | 是 | `"passed" \| "failed" \| "blocked"` |  |
| evidence | 是 | `string` | minLength: 1; maxLength: 4096 |
| dependency_paths | 是 | `Array<string>` | maxItems: 256 |
| process_ids | 否 | `Array<string>` | maxItems: 64 |

## AbsoOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fast_model | 是 | `string` | minLength: 1 |
| slow_model | 是 | `string` | minLength: 1 |

## AgentTask

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| development_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` |  |
| logical_key | 是 | `string` |  |
| managed_by | 否 | `"coordinator" \| "verification"` | default: "coordinator" |
| contract | 是 | `Schemas["AgentTaskContract"]` |  |
| admission_digest | 否 | `(string \| null)` | default: null |
| execution_binding | 否 | `({ [key: string]: unknown } \| null)` | default: null |
| command_check | 否 | `({ [key: string]: unknown } \| null)` | default: null |
| status | 否 | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` | default: "queued" |
| revision | 否 | `number` | default: 1 |
| execution_epoch | 否 | `number` | default: 0 |
| baseline_snapshot_id | 否 | `(string \| null)` | default: null |
| invocation_id | 否 | `(string \| null)` | default: null |
| message | 否 | `string` | default: "" |
| result | 否 | `{ [key: string]: unknown }` |  |
| module_inputs | 否 | `{ [key: string]: unknown }` |  |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | 服务受理时冻结的核验深度，不能作为任务授权。; default: null |

## AgentTaskCancel

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_revision | 是 | `number` | minimum: 1 |
| expected_generation | 是 | `number` | minimum: 1 |

## AgentTaskContract

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| title | 是 | `string` | minLength: 1; maxLength: 160 |
| purpose | 是 | `"analysis" \| "implementation" \| "verification"` |  |
| template_ref | 否 | `(string \| null)` | default: null |
| requested_capabilities | 否 | `(Array<"file_read" \| "file_edit" \| "validation" \| "web_read" \| "artifact_read" \| "skill_read"> \| null)` | default: null |
| task | 是 | `string` | minLength: 1; maxLength: 32768 |
| context | 否 | `string` | default: ""; maxLength: 32768 |
| acceptance_criteria | 是 | `Array<string>` | minItems: 1; maxItems: 64 |
| non_goals | 否 | `Array<string>` | maxItems: 64 |
| writable_paths | 否 | `Array<string>` | maxItems: 256 |
| owner_key | 否 | `(string \| null)` | default: null |
| depends_on | 否 | `Array<string>` | maxItems: 64 |
| input_artifact_ids | 否 | `Array<string>` | 上级明确允许的不可变产物输入。正文中出现标识不会授予读取权限。; maxItems: 4096 |
| images | 否 | `Array<Schemas["InputImageBlock"]>` | maxItems: 16 |
| role_brief | 否 | `string` | 仅作任务指导，不能授权或更改策略。; default: ""; maxLength: 4096 |
| read_paths | 否 | `(Array<Schemas["FileScopeTarget"]> \| null)` | 缩小固定输入范围。省略时继承，空数组表示不能读取文件。; default: null |

## AgentTaskMessage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| task_id | 是 | `string` |  |
| sequence | 是 | `number` |  |
| sender | 是 | `"user" \| "coordinator"` |  |
| kind | 是 | `"clarification" \| "context" \| "guidance"` |  |
| content | 是 | `string` |  |
| created_at | 是 | `string` |  |
| delivered | 否 | `boolean` | default: false |

## AgentTaskMessageCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_revision | 是 | `number` | minimum: 1 |
| expected_generation | 是 | `number` | minimum: 1 |
| client_message_id | 是 | `string` | minLength: 1; maxLength: 200 |
| kind | 否 | `"clarification" \| "context" \| "guidance"` | default: "context" |
| content | 是 | `string` | minLength: 1; maxLength: 32768 |

## AgentTaskMessagePage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["AgentTaskMessage"]>` |  |
| cursor | 否 | `number` | default: 0 |
| next_cursor | 否 | `(number \| null)` | default: null |

## AgentTaskPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["AgentTaskSummary"]>` |  |

## AgentTaskSummary

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| development_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `number` |  |
| logical_key | 是 | `string` |  |
| managed_by | 否 | `"coordinator" \| "verification"` | default: "coordinator" |
| contract | 是 | `Schemas["AgentTaskContract"]` |  |
| admission_digest | 否 | `(string \| null)` | default: null |
| execution_binding | 否 | `({ [key: string]: unknown } \| null)` | default: null |
| command_check | 否 | `({ [key: string]: unknown } \| null)` | default: null |
| status | 否 | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` | default: "queued" |
| revision | 否 | `number` | default: 1 |
| execution_epoch | 否 | `number` | default: 0 |
| baseline_snapshot_id | 否 | `(string \| null)` | default: null |
| invocation_id | 否 | `(string \| null)` | default: null |
| message | 否 | `string` | default: "" |
| result | 否 | `{ [key: string]: unknown }` |  |
| module_inputs | 否 | `{ [key: string]: unknown }` |  |
| pending_message_count | 否 | `number` | default: 0 |
| message_cursor | 否 | `number` | default: 0 |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | 服务受理时冻结的核验深度，不能作为任务授权。; default: null |

## AgentWriteScope

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| allow | 是 | `Array<Schemas["FileScopeAllow"]>` | maxItems: 256 |
| deny | 是 | `Array<Schemas["FileScopeTarget"]>` | maxItems: 256 |


</details>

<details>
<summary>W · 37</summary>

## WorkspaceRegistrationJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"workspace_registration"` |  |
| outcome | 是 | `"registered" \| "created" \| "reused"` |  |
| root_path | 是 | `string` | minLength: 1 |
| workspace_id | 是 | `Schemas["Id"]` |  |
| source_input_id | 是 | `Schemas["Id"]` |  |

## WriteScope

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scope | 是 | `"user" \| "workspace"` |  |
| workspace_id | 否 | `(Schemas["Id"] \| null)` |  |

## WorkspaceAvailability

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` | minLength: 1 |
| workspace_version | 是 | `number` | minimum: 1 |
| root_path | 是 | `string` |  |
| status | 是 | `"available" \| "missing" \| "inaccessible" \| "changed" \| "unknown"` |  |
| checked_at | 是 | `string` | format: "date-time" |

## WorkspaceReassociate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| root_path | 是 | `string` | minLength: 1 |

## Workspace

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| description | 否 | `string` | default: ""; maxLength: 2048 |
| aliases | 否 | `Array<string>` | maxItems: 32 |
| modified_at | 否 | `(string \| null)` |  |
| id | 是 | `string` | minLength: 1 |
| version | 否 | `number` | default: 1; minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| archived | 否 | `boolean` | default: false |
| deleted_at | 否 | `(string \| null)` | default: null |
| root_path | 是 | `string` |  |
| name | 是 | `string` |  |
| vcs_kind | 是 | `"git" \| "none"` |  |
| configuration_version | 否 | `number` | default: 1; minimum: 1 |
| execution_backends | 否 | `Array<"trusted_local" \| "isolated">` |  |
| diagnostics | 否 | `Array<Schemas["Diagnostic"]>` |  |

## WorkspaceCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| description | 否 | `string` | default: ""; maxLength: 2048 |
| aliases | 否 | `Array<string>` | maxItems: 32 |
| root_path | 是 | `string` | minLength: 1 |
| name | 否 | `string` | minLength: 1 |

## WorkspacePatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| description | 否 | `string` | maxLength: 2048 |
| aliases | 否 | `Array<string>` | maxItems: 32 |
| name | 否 | `string` | minLength: 1 |
| archived | 否 | `boolean` |  |

## WorkspaceConfigurationPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `"standard" \| "sim"` |  |
| model_ref | 否 | `(string \| null)` | default: null |
| execution_mode | 否 | `"trusted_local" \| "isolated"` |  |
| memory | 否 | `Schemas["MemorySettings"]` |  |
| search | 否 | `Schemas["SearchSettings"]` |  |
| context | 否 | `Schemas["ContextSettings"]` |  |
| reset_fields | 否 | `Array<string>` | 移除工作区覆盖项以继承用户设置，使用 memory.top_k 等路径。; maxItems: 32 |

## WorkspaceImport

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source_ref | 是 | `Schemas["SourceReference"]` |  |
| selection | 是 | `Array<"configuration" \| "sessions" \| "memories" \| "workflows" \| "skills" \| "agents">` | minItems: 1; uniqueItems: true |
| conflict_policy | 否 | `"reject" \| "rename"` | default: "reject" |

## WorkspaceExport

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| selection | 是 | `Array<"configuration" \| "sessions" \| "memories" \| "workflows" \| "skills" \| "agents">` | minItems: 1; uniqueItems: true |

## WorkspacePage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Workspace"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## WorkingCopy

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| workspace_id | 是 | `Schemas["Id"]` |  |
| session_id | 是 | `Schemas["Id"]` |  |
| root_path | 是 | `string` |  |
| storage_mode | 否 | `"workspace"` | default: "workspace" |
| kind | 是 | `"worktree" \| "snapshot"` |  |
| base_snapshot_id | 是 | `Schemas["Id"]` |  |
| base_head | 否 | `(string \| null)` |  |
| status | 是 | `"preparing" \| "ready" \| "failed" \| "unavailable"` |  |
| job_id | 是 | `Schemas["Id"]` |  |
| captured_at | 是 | `(string \| null)` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |
| capture_job_id | 否 | `(string \| null)` | default: null |
| initial_snapshot_id | 否 | `(string \| null)` | default: null |

## WorkflowNode

类型 `(Schemas["AgentNode"] \| Schemas["BranchNode"] \| Schemas["ApprovalNode"] \| Schemas["McpToolNode"] \| Schemas["SubgraphNode"])`

## WorkflowDocument

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"zeek.workflow/1"` |  |
| id | 是 | `Schemas["Id"]` |  |
| version | 是 | `string` | minLength: 1 |
| $defs | 否 | `{ [key: string]: Schemas["JsonSchemaDocument"] }` |  |
| input_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| state_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| reducers | 否 | `{ [key: string]: Schemas["Reducer"] }` |  |
| nodes | 是 | `{ [key: string]: Schemas["WorkflowNode"] }` |  |
| edges | 是 | `Array<Schemas["Edge"]>` |  |
| loops | 否 | `Array<Schemas["Loop"]>` |  |
| entry | 是 | `string` | minLength: 1 |
| output_bindings | 是 | `{ [key: string]: Schemas["Binding"] }` |  |
| display | 否 | `Schemas["JsonObject"]` |  |
| initial_state | 否 | `{ [key: string]: unknown }` | 显式提供的初始用户状态。必须满足 state_schema，结构中的默认值不会自动生效。; default: {} |

## Workflow

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| name | 是 | `string` |  |
| description | 是 | `string` |  |
| source | 是 | `Schemas["ResourceSource"]` |  |
| enabled | 是 | `boolean` |  |
| current_version_id | 是 | `(Schemas["Id"] \| null)` |  |
| node_types | 是 | `Array<"agent" \| "branch" \| "approval" \| "mcp_tool" \| "subgraph">` |  |
| template_document | 否 | `Schemas["WorkflowDocument"]` |  |

## WorkflowVersion

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| workflow_id | 是 | `Schemas["Id"]` |  |
| document | 是 | `Schemas["WorkflowDocument"]` |  |
| document_digest | 是 | `Schemas["Digest"]` |  |
| compiled_graph_digest | 是 | `Schemas["Digest"]` |  |
| resource_digests | 是 | `{ [key: string]: Schemas["Digest"] }` |  |
| compiler_version | 是 | `string` |  |

## WorkflowCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength: 1 |
| description | 否 | `string` |  |
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| document | 是 | `Schemas["WorkflowDocument"]` |  |
| enabled | 否 | `boolean` | default: false |

## WorkflowPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 否 | `string` | minLength: 1 |
| description | 否 | `string` |  |
| enabled | 否 | `boolean` |  |

## WorkflowSource

类型 `({ "format": "json"; "document": Schemas["WorkflowDocument"] } \| { "format": "yaml"; "yaml": string })`

## WorkflowVersionCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `Schemas["WorkflowSource"]` |  |

## WorkflowValidation

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `Schemas["WorkflowSource"]` |  |
| workspace_id | 否 | `(Schemas["Id"] \| null)` |  |

## WorkflowConversion

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `"conversation" \| "yaml" \| "graph"` |  |
| target | 是 | `"yaml" \| "graph"` |  |
| session_id | 否 | `Schemas["Id"]` |  |
| through_message_id | 否 | `Schemas["Id"]` |  |
| yaml | 否 | `string` | minLength: 1 |
| document | 否 | `Schemas["WorkflowDocument"]` |  |

## WorkflowConversionResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| document | 是 | `(Schemas["WorkflowDocument"] \| null)` |  |
| yaml | 是 | `(string \| null)` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |
| inferred_dependencies | 是 | `Array<string>` |  |
| requires_confirmation | 是 | `true` |  |

## WorkflowRunCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| version_id | 是 | `Schemas["Id"]` |  |
| session_id | 是 | `Schemas["Id"]` |  |
| input | 是 | `Schemas["JsonObject"]` |  |
| debug | 否 | `boolean` | default: false |
| busy_action | 否 | `"reject" \| "queue"` | default: "queue" |

## WorkflowPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Workflow"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## WorkflowVersionPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["WorkflowVersion"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## WorkspaceImportJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"workspace_import"` |  |
| workspace_id | 是 | `Schemas["Id"]` |  |
| imported_counts | 是 | `{ [key: string]: number }` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## WorkspaceExportJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"workspace_export"` |  |
| artifact_id | 是 | `Schemas["Id"]` |  |

## WorkflowConversionJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"workflow_conversion"` |  |
| draft | 是 | `Schemas["WorkflowConversionResult"]` |  |
| usage | 否 | `Schemas["Usage"]` |  |

## WorkingCopySettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| max_file_bytes | 否 | `number` | default: 67108864; minimum: 1 |
| max_files | 否 | `number` | default: 100000; minimum: 1 |
| max_total_bytes | 否 | `number` | default: 2147483648; minimum: 1 |
| prepare_timeout_seconds | 否 | `number` | default: 300; minimum: 1 |
| capture_attempts | 否 | `number` | default: 3; minimum: 1 |
| max_diff_bytes | 否 | `number` | default: 1048576; minimum: 1 |
| max_diff_lines | 否 | `number` | default: 10000; minimum: 1 |
| exclude | 否 | `Array<string>` |  |
| include | 否 | `Array<string>` |  |

## WorkingCopyJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"working_copy"` | default: "working_copy" |
| working_copy_id | 是 | `string` | minLength: 1 |
| snapshot_id | 是 | `string` | minLength: 1 |
| root_path | 是 | `string` | minLength: 1 |

## WorkflowNodeEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workflow_version_id | 是 | `Schemas["Id"]` |  |
| graph_path | 是 | `Array<string>` |  |
| node_id | 是 | `string` | minLength: 1 |
| native_task_id | 是 | `string` | minLength: 1 |
| stage | 是 | `"execute" \| "complete"` |  |
| status | 是 | `"started" \| "completed" \| "waiting" \| "failed" \| "cancelled"` |  |

## WorkflowNodeEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"workflow.node"` |  |
| payload | 是 | `Schemas["WorkflowNodeEventPayload"]` |  |

## WatsonxOptions

额外属性 `false` · 条件 oneOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| api_version | 是 | `string` | pattern: "^\\d{4}-\\d{2}-\\d{2}$" |
| project_id | 否 | `(string \| null)` | default: null |
| space_id | 否 | `(string \| null)` | default: null |
| mode | 否 | `"foundation" \| "deployment"` | default: "foundation" |
| auth_mode | 否 | `"iam_api_key" \| "bearer"` | default: "iam_api_key" |
| iam_url | 否 | `string` | default: "https://iam.cloud.ibm.com/identity/token" |

## WorkspacePreview

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| kind | 是 | `"directory" \| "text" \| "image" \| "binary"` |  |
| entries | 否 | `Array<Schemas["WorkspacePreviewEntry"]>` |  |
| next_offset | 否 | `(number \| null)` |  |
| text | 否 | `(string \| null)` |  |
| page | 否 | `(Schemas["ChangeTextPage"] \| null)` |  |
| media_type | 否 | `(string \| null)` |  |
| content_base64 | 否 | `(string \| null)` |  |
| byte_length | 否 | `number` | default: 0 |
| truncated | 否 | `boolean` | default: false |

## WorkspacePreviewEntry

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| kind | 是 | `"directory" \| "file"` |  |

## WorkspaceGitChanges

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` |  |
| state | 是 | `"ready" \| "not_repository"` |  |
| branch | 否 | `(string \| null)` |  |
| head | 否 | `(string \| null)` |  |
| revision | 否 | `(string \| null)` |  |
| files | 否 | `Array<Schemas["GitChangedFile"]>` |  |
| total | 否 | `number` | default: 0; minimum: 0 |
| next_offset | 否 | `(number \| null)` |  |
| checked_at | 是 | `string` | format: "date-time" |


</details>

<details>
<summary>I · 19</summary>

## Id

不透明标识，客户端不能据此推导文件路径。

类型 `string`

## InputTextBlock

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"text"` |  |
| text | 是 | `string` | minLength: 1 |

## InputImageBlock

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"image"` |  |
| artifact_id | 是 | `Schemas["Id"]` |  |
| detail | 否 | `"auto" \| "low" \| "high"` | default: "auto" |

## InputBlock

类型 `(Schemas["InputTextBlock"] \| Schemas["InputImageBlock"])`

## Invocation

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength: 1 |
| version | 否 | `number` | default: 1; minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| run_id | 是 | `string` | minLength: 1 |
| parent_id | 否 | `(string \| null)` | default: null |
| kind | 是 | `"main_agent" \| "subagent" \| "command_check" \| "workflow"` |  |
| agent_ref | 否 | `(string \| null)` | default: null |
| task_id | 否 | `(string \| null)` | default: null |
| title | 否 | `(string \| null)` | default: null |
| depth | 否 | `number` | default: 0; minimum: 0 |
| generation | 是 | `number` | minimum: 1 |
| status | 否 | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` | default: "running" |
| model_ref | 否 | `(string \| null)` | default: null |
| summary | 否 | `(string \| null)` | default: null |
| structured_result | 否 | `({ [key: string]: Schemas["JsonValue"] } \| null)` | default: null |
| artifact_ids | 否 | `Array<string>` |  |
| usage | 否 | `Schemas["Usage"]` |  |
| debug_capabilities | 否 | `Array<"events" \| "context" \| "state" \| "node_breakpoints">` |  |
| input_snapshot_id | 否 | `(string \| null)` | default: null |
| output_snapshot_id | 否 | `(string \| null)` | default: null |
| output_integrated | 否 | `boolean` | default: false |
| phases | 否 | `Array<Schemas["PhaseSummary"]>` |  |

## InvocationPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Invocation"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## IntentDecision

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| acceptance_outcomes | 否 | `Array<Schemas["UserOutcome"]>` | 实施前选定的用户可见验收结果。旧版决定可能省略。; maxItems: 16 |
| intent | 是 | `"code_change" \| "question" \| "debug" \| "research"` |  |
| complexity | 是 | `"simple" \| "moderate" \| "complex"` |  |
| estimated_files | 是 | `number` | minimum: 0; maximum: 100000 |
| needs_verification | 是 | `boolean` | 执行后是否还需验收。只读检查、解释或取证本身可以是主要工作，仅委派这些工作不会自动要求二次复核。 |
| independent_verification | 否 | `boolean` | 用户或项目是否明确要求在主要工作之后独立验收。委派主要只读分析本身不构成此要求。; default: false |
| verification_risks | 否 | `Array<"permissions" \| "credentials" \| "isolation" \| "data_integrity" \| "recovery" \| "destructive_effects">` | 需要加强核验的敏感行为变更。; default: [] |
| reason | 是 | `string` | minLength: 1; maxLength: 2048 |

## ImportPlanCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source_ref | 是 | `Schemas["SourceReference"]` |  |
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| conflict_policy | 否 | `"reject" \| "rename"` | default: "reject" |

## InstallationPlan

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| kind | 是 | `"skill" \| "plugin"` |  |
| source_ref | 是 | `Schemas["SourceReference"]` |  |
| digest | 是 | `Schemas["Digest"]` |  |
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| components | 是 | `Array<Schemas["ResourceSource"]>` |  |
| dependencies | 是 | `Array<string>` |  |
| permissions | 是 | `Array<string>` |  |
| approval_ids | 是 | `Array<Schemas["Id"]>` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |
| expires_at | 是 | `string` | format: "date-time" |
| status | 是 | `"ready" \| "awaiting_approval" \| "approved" \| "executing" \| "completed" \| "failed" \| "expired"` |  |
| job_id | 否 | `(Schemas["Id"] \| null)` |  |
| archive_artifact_id | 否 | `(Schemas["Id"] \| null)` |  |

## InstallationExecute

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| plan_digest | 是 | `Schemas["Digest"]` |  |
| expected_version | 是 | `number` | minimum: 1 |

## InputRequestEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| question_id | 是 | `Schemas["Id"]` |  |
| prompt | 是 | `string` |  |
| input_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| reason | 是 | `string` |  |

## InputRequestEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"input.request"` |  |
| payload | 是 | `Schemas["InputRequestEventPayload"]` |  |

## InputProgressEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_id | 是 | `Schemas["Id"]` |  |
| status | 是 | `"pending" \| "applied" \| "rejected" \| "superseded"` |  |
| applied_generation | 是 | `(number \| null)` |  |

## InputProgressEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"input.accepted" \| "input.applied"` |  |
| payload | 是 | `Schemas["InputProgressEventPayload"]` |  |

## InstallationJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"installation"` |  |
| resource_kind | 是 | `"skill" \| "plugin"` |  |
| installed_resource_id | 是 | `Schemas["Id"]` |  |
| environment_id | 是 | `(Schemas["Id"] \| null)` |  |

## IndexRebuild

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| index_name | 是 | `"memory_keyword" \| "memory_semantic"` |  |
| scope | 否 | `"user" \| "workspace"` | default: "user" |
| workspace_id | 否 | `(string \| null)` | default: null |

## IndexRebuildCancel

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `number` | minimum: 1 |

## IndexRebuildJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"index_rebuild"` | default: "index_rebuild" |
| index_name | 是 | `"memory_keyword" \| "memory_semantic"` |  |
| items_indexed | 是 | `number` | minimum: 0 |
| items_skipped | 否 | `number` | default: 0; minimum: 0 |
| scope | 否 | `"user" \| "workspace"` | default: "user" |
| workspace_id | 否 | `(string \| null)` | default: null |
| usage | 否 | `Schemas["Usage"]` |  |
| diagnostics | 否 | `Array<Schemas["Diagnostic"]>` |  |

## InstallationSettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| max_files | 否 | `number` | default: 10000; minimum: 1 |
| max_file_bytes | 否 | `number` | default: 8388608; minimum: 1 |
| max_package_bytes | 否 | `number` | default: 67108864; minimum: 1 |
| max_archive_bytes | 否 | `number` | default: 67108864; minimum: 1 |
| source_timeout_seconds | 否 | `number` | default: 120; minimum: 1 |
| install_timeout_seconds | 否 | `number` | default: 600; minimum: 1 |
| plan_ttl_seconds | 否 | `number` | default: 1800; minimum: 1 |


</details>

<details>
<summary>D · 10</summary>

## Digest

规范化内容的 SHA-256。

类型 `string`

## Diagnostic

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| code | 是 | `string` |  |
| message | 是 | `string` |  |
| path | 否 | `(string \| null)` |  |
| severity | 是 | `"error" \| "warning" \| "info"` |  |
| details | 否 | `Schemas["JsonObject"]` |  |

## DiscoveredModel

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"discovered"` |  |
| name | 是 | `string` | minLength: 1 |
| display_name | 否 | `(string \| null)` | default: null |
| created_at | 否 | `(string \| null)` | default: null |
| max_input_tokens | 否 | `(number \| null)` | default: null |
| max_output_tokens | 否 | `(number \| null)` | default: null |
| context_window_tokens | 否 | `(number \| null)` | default: null |
| context_window_kind | 否 | `("shared" \| "input" \| null)` | default: null |
| vision | 否 | `(boolean \| null)` | default: null |
| tool_calling | 否 | `(boolean \| null)` | default: null |
| structured_output | 否 | `(boolean \| null)` | default: null |
| reasoning | 否 | `(boolean \| null)` | default: null |
| reasoning_effort_levels | 否 | `(Array<string> \| null)` | default: null |
| reasoning_effort_default | 否 | `(string \| null)` | default: null |
| image_media_types | 否 | `(Array<string> \| null)` | default: null |
| input_modalities | 否 | `(Array<string> \| null)` | default: null |
| output_modalities | 否 | `(Array<string> \| null)` | default: null |
| metadata_sources | 否 | `Array<Schemas["ModelMetadataSource"]>` |  |
| capability_source | 否 | `"discovered"` | default: "discovered" |
| source | 否 | `"provider"` | default: "provider" |

## DebugState

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checkpoint_ref | 是 | `Schemas["CheckpointRef"]` |  |
| superstep | 是 | `number` | minimum: 0 |
| next_nodes | 是 | `Array<string>` |  |
| values | 是 | `Schemas["JsonObject"]` |  |
| editable_fields | 是 | `Array<string>` |  |
| debug_capabilities | 是 | `Array<"state" \| "step" \| "node_breakpoints" \| "update">` |  |

## DebugStep

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `number` | minimum: 1 |
| expected_generation | 是 | `number` | minimum: 1 |
| checkpoint_ref | 是 | `Schemas["CheckpointRef"]` |  |

## DebugUpdate

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `number` | minimum: 1 |
| expected_generation | 是 | `number` | minimum: 1 |
| checkpoint_ref | 是 | `Schemas["CheckpointRef"]` |  |
| mode | 是 | `"update" \| "skip"` |  |
| values | 否 | `Schemas["JsonObject"]` |  |
| node_id | 否 | `string` | minLength: 1 |
| replacement_output | 否 | `Schemas["JsonValue"]` |  |

## Development

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness | 否 | `(Schemas["HarnessPolicy"] \| null)` | default: null |
| id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| goal | 是 | `string` | maxLength: 32768 |
| acceptance_criteria | 否 | `Array<string>` |  |
| status | 否 | `"open" \| "active" \| "waiting" \| "paused" \| "completed" \| "cancelled" \| "recovery_required"` | default: "open" |
| revision | 否 | `number` | default: 1 |
| execution_epoch | 否 | `number` | default: 0 |
| active_run_id | 否 | `(string \| null)` | default: null |
| created_at | 是 | `string` |  |
| updated_at | 是 | `string` |  |
| completed_at | 否 | `(string \| null)` | default: null |
| baseline_refresh_required | 否 | `boolean` | default: false |
| module_pipeline | 否 | `(Schemas["ModulePipelineState"] \| null)` | default: null |
| automatic_repair_limit | 否 | `(number \| null)` | default: null |
| automatic_repair_receipts | 否 | `Array<string>` | maxItems: 3 |
| verification_policy | 否 | `(Schemas["VerificationPolicy"] \| null)` | default: null |

## DevelopmentPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Development"]>` |  |

## DevelopmentAbandon

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|

## DelegationPolicy

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 否 | `boolean` | default: false |
| template_refs | 否 | `Array<string>` | maxItems: 64 |


</details>

<details>
<summary>J · 11</summary>

## JsonValue

应用定义的有限 JSON 值。未知工具字段只允许出现在显式动态值中。

类型 `unknown`

## JsonObject

应用定义的 JSON 对象，仍受外层请求结构约束。

类型 `{ [key: string]: Schemas["JsonValue"] }`

## JsonSchemaDocument

受限的 JSON Schema 2020-12，仅允许本地 $ref。服务校验可用词汇。

类型 `{ [key: string]: Schemas["JsonValue"] }`

## JobAccepted

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| job_id | 是 | `Schemas["Id"]` |  |
| status | 是 | `"queued" \| "running" \| "waiting_approval"` |  |
| operation_id | 否 | `(Schemas["Id"] \| null)` |  |
| links | 是 | `{ [key: string]: string }` |  |

## JobStatus

类型 `"queued" \| "running" \| "cancelling" \| "waiting_approval" \| "succeeded" \| "failed" \| "cancelled" \| "recovery_required"`

## Job

额外属性 `true` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| kind | 是 | `"workspace_import" \| "workspace_registration" \| "workspace_export" \| "fork" \| "export" \| "share" \| "installation" \| "git" \| "memory_extraction" \| "mcp_connection" \| "index_rebuild" \| "provider_test" \| "model_discovery" \| "workflow_conversion" \| "working_copy" \| "changeset" \| "approval_continuation" \| "hyper_coordination" \| "hyper_conversation" \| "hyper_review" \| "hyper_experience" \| "session_title" \| "session_delete"` |  |
| status | 是 | `Schemas["JobStatus"]` |  |
| run_id | 否 | `(Schemas["Id"] \| null)` |  |
| attempts | 是 | `number` | minimum: 0 |
| result | 是 | `(Schemas["JobResult"] \| null)` |  |
| artifact_ids | 是 | `Array<Schemas["Id"]>` |  |
| approval_ids | 是 | `Array<Schemas["Id"]>` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## JobPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Job"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## JobEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| job_id | 是 | `Schemas["Id"]` |  |
| kind | 否 | `string` | 记录版本对应的作业类型。旧事件可能省略。; minLength: 1 |
| attempts | 否 | `number` | minimum: 0 |
| updated_at | 否 | `string` | format: "date-time" |
| working_copy_id | 否 | `Schemas["Id"]` |  |
| version | 是 | `number` | minimum: 1 |
| status | 是 | `Schemas["JobStatus"]` |  |
| result_url | 否 | `(string \| null)` |  |

## JobEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `Schemas["Id"]` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"job.status"` |  |
| payload | 是 | `Schemas["JobEventPayload"]` |  |

## JobResult

类型 `(Schemas["ApprovalContinuationJobResult"] \| Schemas["HyperCoordinationJobResult"] \| Schemas["HyperConversationJobResult"] \| Schemas["HyperReviewJobResult"] \| Schemas["HyperExperienceJobResult"] \| Schemas["SessionTitleJobResult"] \| Schemas["McpConnectionJobResult"] \| Schemas["WorkspaceImportJobResult"] \| Schemas["WorkspaceRegistrationJobResult"] \| Schemas["WorkspaceExportJobResult"] \| Schemas["ForkJobResult"] \| Schemas["ExportJobResult"] \| Schemas["ShareJobResult"] \| Schemas["InstallationJobResult"] \| Schemas["GitJobResult"] \| Schemas["MemoryExtractionJobResult"] \| Schemas["IndexRebuildJobResult"] \| Schemas["ProviderTestJobResult"] \| Schemas["ModelDiscoveryJobResult"] \| Schemas["WorkflowConversionJobResult"] \| Schemas["WorkingCopyJobResult"] \| Schemas["ChangeSetJobResult"] \| Schemas["SessionDeleteJobResult"])`

## JobResume

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `number` | minimum: 1 |


</details>

<details>
<summary>P · 28</summary>

## Permission

类型 `"workspace_readonly" \| "workspace_full" \| "full"`

## PhaseSummary

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| intent | 否 | `(Schemas["IntentDecision"] \| null)` | default: null |
| details | 否 | `{ [key: string]: unknown }` | default: {} |
| phase | 是 | `"context" \| "intent" \| "execute" \| "verify" \| "fix" \| "response"` |  |
| iteration | 是 | `number` | minimum: 0 |
| status | 是 | `"started" \| "completed" \| "skipped" \| "failed"` |  |
| reason | 否 | `(string \| null)` |  |
| usage | 是 | `Schemas["Usage"]` |  |
| generation | 否 | `number \| null` | default: null; minimum: 1 |

## PipelineSettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 否 | `boolean` | default: true |
| intent | 否 | `"auto" \| "always" \| "off"` | default: "auto" |
| intent_model_ref | 否 | `(string \| null)` | default: null |
| verification | 否 | `Schemas["VerificationSettings"]` |  |

## Process

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| joint_browser | 否 | `(Schemas["HyperBrowserObservation"] \| null)` |  |
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| invocation_id | 否 | `(Schemas["Id"] \| null)` |  |
| operation_id | 是 | `Schemas["Id"]` |  |
| generation | 是 | `(number \| null)` |  |
| execution_context | 是 | `Schemas["ExecutionContext"]` |  |
| command_digest | 是 | `Schemas["Digest"]` |  |
| status | 是 | `"starting" \| "running" \| "stopping" \| "exited" \| "failed" \| "recovery_required"` |  |
| started_at | 否 | `(string \| null)` |  |
| finished_at | 否 | `(string \| null)` |  |
| exit_code | 是 | `(number \| null)` |  |
| termination_reason | 是 | `("completed" \| "cancelled" \| "timeout" \| "budget" \| "error" \| "unknown" \| null)` |  |
| stdout_artifact_id | 是 | `(Schemas["Id"] \| null)` |  |
| stderr_artifact_id | 是 | `(Schemas["Id"] \| null)` |  |
| output_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |

## ProcessStop

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `number` | minimum: 1 |
| expected_generation | 是 | `(number \| null)` |  |
| reason | 否 | `string` |  |

## ProcessPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Process"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## ProviderIntegration

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | pattern: "^[a-z0-9][a-z0-9-]{0,79}$" |
| name | 是 | `string` |  |
| built_in | 否 | `true` | default: true |
| kind | 是 | `"native_sdk" \| "protocol" \| "alias"` |  |
| package | 是 | `string` | 原生集成包标识。不能据此安装或推断依赖兼容性。 |
| import_path | 是 | `string` |  |
| documentation_url | 是 | `string` | format: "uri" |
| implementation_status | 是 | `"available" \| "pending"` | 适配器实现状态。凭据、服务就绪和联网实测需另行确认。 |
| supported_protocols | 是 | `Array<"openai_chat" \| "openai_responses" \| "anthropic_messages" \| "google_genai" \| "ollama_chat" \| "cohere_chat" \| "contextual_generate" \| "runpod_jobs" \| "kinetica_sql" \| "google_vertex" \| "anthropic_vertex" \| "bedrock_converse" \| "watsonx_chat" \| "oci_chat" \| "oci_deployment" \| "apple_foundation" \| "kalibr_router" \| "spendguard">` | 当前可执行的受管协议。待适配时为空，不会自动替换协议。 |
| default_base_urls | 否 | `{ [key: string]: string }` | 建议的公共根地址。不会自动连接或覆盖显式配置。 |
| alias_of | 否 | `(string \| null)` | default: null |
| constraints | 否 | `Array<string>` |  |

## ProviderIntegrationCatalog

内置类型的完整有限清单。无需分页、导入 SDK、发现模型或联网。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| revision | 是 | `string` |  |
| source_url | 是 | `string` | format: "uri" |
| items | 是 | `Array<Schemas["ProviderIntegration"]>` |  |

## ProviderDefinition

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength: 1 |
| protocol | 是 | `"openai_chat" \| "openai_responses" \| "anthropic_messages" \| "google_genai" \| "ollama_chat" \| "cohere_chat" \| "contextual_generate" \| "runpod_jobs" \| "kinetica_sql" \| "google_vertex" \| "anthropic_vertex" \| "bedrock_converse" \| "watsonx_chat" \| "oci_chat" \| "oci_deployment" \| "apple_foundation" \| "kalibr_router" \| "spendguard"` |  |
| integration_id | 否 | `(string \| null)` | 可选的内置类型，省略时保留自定义协议配置。; default: null |
| sdk_runtime_ref | 否 | `(string \| null)` | 历史 SDK 引用，可选。原生适配器无需安装或运行 SDK。; default: null |
| base_url | 是 | `string` | format: "uri" |
| azure_openai | 否 | `(Schemas["AzureOpenAIOptions"] \| null)` | 仅 AzureChatOpenAI 必需。模型名称对应部署。; default: null |
| shroud | 否 | `(Schemas["ShroudOptions"] \| null)` | 仅 1Claw 必需，credential_ref 标识智能体 API 密钥。; default: null |
| cloudflare | 否 | `(Schemas["CloudflareOptions"] \| null)` | 仅 Cloudflare Workers AI 必需，标识账号路由。; default: null |
| credential_ref | 否 | `(string \| null)` | default: null |
| watsonx | 否 | `(Schemas["WatsonxOptions"] \| null)` | default: null |
| oci | 否 | `(Schemas["OCIOptions"] \| null)` | default: null |
| cloud_identity | 否 | `(Schemas["CloudIdentityOptions"] \| null)` | default: null |
| kalibr | 否 | `(Schemas["KalibrOptions"] \| null)` | default: null |
| spendguard | 否 | `(Schemas["SpendGuardOptions"] \| null)` | default: null |
| bedrock | 否 | `(Schemas["BedrockOptions"] \| null)` | 仅 ChatBedrock 必需，明确选择 AWS 区域。; default: null |
| vertex | 否 | `(Schemas["VertexOptions"] \| null)` | 仅 Vertex 必需，固定项目、区域和 API 版本。; default: null |
| abso | 否 | `(Schemas["AbsoOptions"] \| null)` | 仅 ChatAbso 必需，选择两个上游路由候选。; default: null |
| model_profiles | 是 | `Array<Schemas["ModelProfile"]>` |  |
| embedding_profile | 否 | `(Schemas["EmbeddingProfile"] \| null)` | default: null |
| fallback_model_refs | 否 | `Array<string>` |  |

## Provider

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| definition | 是 | `Schemas["ProviderDefinition"]` |  |
| source | 是 | `Schemas["ResourceSource"]` |  |
| enabled | 是 | `boolean` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## ProviderCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 是 | `Schemas["ProviderDefinition"]` |  |
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| enabled | 否 | `boolean` | default: false |

## ProviderPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 否 | `Schemas["ProviderDefinition"]` |  |
| enabled | 否 | `boolean` |  |

## ProviderTest

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| model_ref | 否 | `string` |  |
| test_kind | 否 | `"chat" \| "embedding"` | default: "chat" |

## Plugin

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| name | 是 | `string` |  |
| package_version | 是 | `string` |  |
| package_digest | 是 | `Schemas["Digest"]` |  |
| source | 是 | `Schemas["ResourceSource"]` |  |
| enabled | 是 | `boolean` |  |
| environment_id | 否 | `(Schemas["Id"] \| null)` |  |
| components | 是 | `Array<Schemas["ResourceSource"]>` |  |
| status | 是 | `"installed" \| "disabled" \| "unavailable"` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## PluginPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 是 | `boolean` |  |

## ProviderPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Provider"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## PluginPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Plugin"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## PhaseEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| intent | 否 | `(Schemas["IntentDecision"] \| null)` |  |
| details | 否 | `{ [key: string]: unknown }` |  |
| phase | 是 | `"context" \| "intent" \| "execute" \| "verify" \| "fix" \| "response"` |  |
| iteration | 是 | `number` | minimum: 0 |
| status | 是 | `"started" \| "completed" \| "skipped" \| "failed"` |  |
| reason | 否 | `(string \| null)` |  |
| generation | 否 | `number \| null` | default: null; minimum: 1 |

## PhaseEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"phase.change"` |  |
| payload | 是 | `Schemas["PhaseEventPayload"]` |  |

## ProcessStatusEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| process_id | 是 | `Schemas["Id"]` |  |
| version | 是 | `number` | minimum: 1 |
| status | 是 | `"starting" \| "running" \| "stopping" \| "exited" \| "failed" \| "recovery_required"` |  |
| exit_code | 是 | `(number \| null)` |  |
| termination_reason | 否 | `(string \| null)` |  |

## ProcessStatusEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"process.status"` |  |
| payload | 是 | `Schemas["ProcessStatusEventPayload"]` |  |

## ProcessOutputEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| process_id | 是 | `Schemas["Id"]` |  |
| stream | 是 | `"stdout" \| "stderr"` |  |
| output_offset | 是 | `number` | minimum: 0 |
| text | 是 | `string` |  |
| artifact_id | 是 | `Schemas["Id"]` |  |

## ProcessOutputEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"process.output"` |  |
| payload | 是 | `Schemas["ProcessOutputEventPayload"]` |  |

## ProviderTestJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"provider_test"` |  |
| provider_id | 是 | `Schemas["Id"]` |  |
| test_kind | 是 | `"chat" \| "embedding"` |  |
| valid | 是 | `boolean` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |
| usage | 是 | `Schemas["Usage"]` |  |

## ProviderScopeTarget

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| write_scope | 是 | `Schemas["WriteScope"]` |  |

## ProviderScopeMigration

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| preview_digest | 是 | `string` | minLength: 1 |
| copy_credentials | 否 | `boolean` | default: false |

## ProviderScopePreview

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| provider_id | 是 | `string` |  |
| source_scope | 是 | `Schemas["WriteScope"]` |  |
| target_scope | 是 | `Schemas["WriteScope"]` |  |
| digest | 是 | `string` |  |
| credential_copies | 否 | `Array<string>` |  |
| session_ids | 否 | `Array<string>` |  |
| configuration_paths | 否 | `Array<string>` |  |
| blockers | 否 | `Array<string>` |  |

## ProviderScopeMigrationResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| provider | 是 | `Schemas["Provider"]` |  |
| previous_provider_id | 是 | `string` |  |
| updated_session_ids | 否 | `Array<string>` |  |
| copied_credential_ids | 否 | `Array<string>` |  |


</details>

<details>
<summary>E · 13</summary>

## ExecutionMode

类型 `"trusted_local" \| "isolated"`

## ErrorCode

类型 `"invalid_request" \| "invalid_workflow" \| "invalid_tool_group" \| "node_type_not_supported" \| "local_access_required" \| "permission_denied" \| "origin_rejected" \| "host_rejected" \| "resource_not_found" \| "session_busy" \| "approval_resolved" \| "run_generation_conflict" \| "merge_conflict" \| "idempotency_conflict" \| "event_cursor_expired" \| "snapshot_expired" \| "checkpoint_expired" \| "preview_expired" \| "version_conflict" \| "version_required" \| "capacity_exceeded" \| "dependency_unavailable" \| "system_keyring_unavailable" \| "env_missing" \| "model_capability_unsupported" \| "credential_unavailable" \| "unsupported_media_type" \| "payload_too_large" \| "range_not_satisfiable" \| "operation_result_unknown" \| "dependency_conflict" \| "internal_error"`

## ErrorResponse

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| error | 是 | `{ "code": Schemas["ErrorCode"]; "message": string; "retryable": boolean; "request_id": Schemas["Id"]; "details"?: Schemas["JsonObject"]; [key: string]: unknown }` |  |

## ExportOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| format | 是 | `Schemas["FormatSelection"]` |  |
| include_subagent_details | 否 | `boolean` | default: false |
| include_artifacts | 否 | `boolean` | default: false |
| include_images | 否 | `boolean` | default: false |

## ExecutionContext

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| mode | 是 | `Schemas["ExecutionMode"]` |  |
| environment_id | 否 | `(Schemas["Id"] \| null)` |  |
| working_copy_id | 否 | `(Schemas["Id"] \| null)` |  |
| trusted_host_mcp | 否 | `boolean` | default: false |

## EffectiveConfiguration

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| version | 是 | `number` | minimum: 1 |
| config_digest | 是 | `string` |  |
| effective | 是 | `{ [key: string]: Schemas["JsonValue"] }` |  |
| source_layers | 是 | `Array<Schemas["ResourceSource"]>` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |
| inherited | 否 | `{ [key: string]: Schemas["JsonValue"] }` |  |
| overrides | 否 | `{ [key: string]: Schemas["JsonValue"] }` |  |

## EmbeddingProfile

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| base_url | 是 | `string` | format: "uri" |
| model | 是 | `string` | minLength: 1 |
| dimensions | 是 | `number` | 期望的向量和存储索引宽度，按实际响应校验。; minimum: 1 |
| request_dimensions | 否 | `(number \| null)` | 可选的 API 维数参数。指定时须等于 dimensions，省略或 null 时不发送。 |
| credential_ref | 否 | `(Schemas["Id"] \| null)` |  |

## EnvironmentCredentialCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `"env"` |  |
| kind | 是 | `Schemas["CredentialKind"]` |  |
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| label | 否 | `string` |  |
| env_var | 是 | `string` | pattern: "^[A-Za-z_][A-Za-z0-9_]*$" |

## ErrorPolicy

类型 `({ "mode": "pause" \| "terminate" } \| { "mode": "skip"; "replacement_output": Schemas["JsonValue"] })`

## Edge

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| from | 是 | `string` | minLength: 1 |
| to | 是 | `string` | minLength: 1 |

## ExportJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"export"` |  |
| artifact_id | 是 | `Schemas["Id"]` |  |
| format | 是 | `Schemas["FormatSelection"]` |  |

## ExportSettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| max_bytes | 否 | `number` | default: 67108864; minimum: 1 |
| gist_file_bytes | 否 | `number` | default: 1048576; minimum: 1 |
| gist_total_bytes | 否 | `number` | default: 5242880; minimum: 1 |
| gist_max_files | 否 | `number` | default: 20; minimum: 1 |
| preview_ttl_seconds | 否 | `number` | default: 1800; minimum: 1 |

## EventPosition

本次读取可见的最后一个事件。不能用于授权操作或恢复事件流。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1; maxLength: 256 |
| sequence | 是 | `number` | minimum: 0 |


</details>

<details>
<summary>R · 26</summary>

## ResourceSource

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scope | 是 | `"builtin" \| "user_common" \| "user_zeek" \| "workspace_common" \| "workspace_zeek" \| "plugin"` |  |
| scope_id | 否 | `(Schemas["Id"] \| null)` |  |
| path | 否 | `(string \| null)` |  |
| qualified_name | 是 | `string` |  |
| writable | 是 | `boolean` |  |
| digest | 否 | `(Schemas["Digest"] \| null)` |  |

## RunAccepted

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_selection_applied | 否 | `boolean` | default: false |
| turn_id | 是 | `Schemas["Id"]` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| status | 是 | `Schemas["RunStatus"]` |  |
| generation | 是 | `number` | minimum: 1 |
| version | 是 | `number` | minimum: 1 |
| links | 是 | `{ [key: string]: string }` |  |

## RunStatus

类型 `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"`

## Run

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default: null |
| harness_mode_source | 否 | `("draft" \| "workspace" \| "user" \| "default" \| null)` | default: null |
| pending_hyper_adoption | 否 | `(string \| null)` | 已选工单等待原生执行边界。选择本身不授予执行权限。 |
| execution_limit_ref | 否 | `(string \| null)` |  |
| execution_limit | 否 | `(Schemas["RunExecutionLimit"] \| null)` |  |
| awaiting_children | 否 | `boolean` | 协调方等待后台子任务进展，本次运行仍然活跃。; default: false |
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| turn_id | 是 | `Schemas["Id"]` |  |
| session_id | 是 | `Schemas["Id"]` |  |
| status | 是 | `Schemas["RunStatus"]` |  |
| reason | 否 | `string` | 可公开的最新运行状态原因，重新加载快照后仍保留。 |
| generation | 是 | `number` | minimum: 1 |
| thread_id | 是 | `Schemas["Id"]` |  |
| workflow_version_id | 否 | `(Schemas["Id"] \| null)` |  |
| config_digest | 是 | `Schemas["Digest"]` |  |
| graph_version | 是 | `string` |  |
| elapsed_ms | 是 | `number` | minimum: 0 |
| prior_elapsed_ms | 否 | `number` | 之前各安全交接段累计的活动时间。仅在显示时加上 elapsed_ms。; default: 0; minimum: 0 |
| checkpoint_ref | 否 | `(Schemas["CheckpointRef"] \| null)` |  |
| checkpoint_sync | 是 | `"unverified" \| "confirmed" \| "mismatch"` |  |
| pending_input_ids | 是 | `Array<Schemas["Id"]>` |  |
| pending_approval_ids | 是 | `Array<Schemas["Id"]>` |  |
| usage | 是 | `Schemas["Usage"]` |  |
| origin_run_id | 否 | `(Schemas["Id"] \| null)` |  |
| retry_of_run_id | 否 | `(Schemas["Id"] \| null)` |  |
| phases | 是 | `Array<Schemas["PhaseSummary"]>` |  |
| development_id | 否 | `(string \| null)` | default: null |

## RunExecutionLimit

由宿主签发，与运行及原始授权绑定的权限上限。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| development_history_only | 否 | `boolean` | 将自动引入的会话历史限制在本次独立开发内。; default: false |
| source_passages_verified | 否 | `boolean` | default: false |
| allowed_model_routes | 否 | `({ [key: string]: string } \| null)` |  |
| id | 是 | `Schemas["Id"]` |  |
| work_item_id | 是 | `Schemas["Id"]` |  |
| mandate_id | 是 | `Schemas["Id"]` |  |
| mandate_revision | 是 | `number` | minimum: 1 |
| permission_level | 是 | `"workspace_readonly" \| "workspace_full" \| "full"` |  |
| authorized_permission | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| permission_epoch | 否 | `number` | default: 0; minimum: 0 |

## RunMetrics

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| harness_mode | 是 | `("standard" \| "sim" \| null)` |  |
| harness_mode_source | 是 | `("draft" \| "workspace" \| "user" \| "default" \| null)` |  |
| requests | 是 | `number` | minimum: 0 |
| usage | 是 | `Schemas["Usage"]` |  |
| partial_usage | 否 | `{ [key: string]: Schemas["UsageSubtotal"] }` |  |
| actor | 是 | `{ [key: string]: Schemas["UsageBreakdown"] }` |  |
| activity | 是 | `{ [key: string]: Schemas["UsageBreakdown"] }` |  |
| input_estimates | 是 | `{ [key: string]: (number \| null) }` |  |
| latest_input | 是 | `{ [key: string]: (number \| null) }` |  |
| working_context | 是 | `{ [key: string]: (number \| string) }` |  |

## RunInput

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| run_id | 是 | `Schemas["Id"]` |  |
| kind | 是 | `"steer" \| "answer"` |  |
| status | 是 | `"pending" \| "applied" \| "rejected" \| "superseded"` |  |
| expected_generation | 是 | `number` | minimum: 1 |
| applied_generation | 是 | `(number \| null)` |  |
| input | 是 | `Schemas["UserInput"]` |  |
| question_id | 否 | `(Schemas["Id"] \| null)` |  |

## RunInputCreate

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"steer" \| "answer"` |  |
| input | 是 | `Schemas["UserInput"]` |  |
| expected_generation | 是 | `number` | minimum: 1 |
| question_id | 否 | `Schemas["Id"]` |  |

## RunCancel

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `number` | minimum: 1 |
| expected_generation | 是 | `number` | minimum: 1 |
| reason | 否 | `string` |  |

## ResumePreviewCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checkpoint_ref | 是 | `Schemas["CheckpointRef"]` |  |
| expected_generation | 是 | `number` | minimum: 1 |

## ResumePreview

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength: 1 |
| version | 否 | `number` | default: 1; minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| preview_id | 是 | `string` |  |
| side_effects | 是 | `Array<Schemas["Operation"]>` |  |
| file_differences | 是 | `Array<Schemas["ChangeFile"]>` |  |
| source_run_id | 是 | `string` |  |
| source_version | 是 | `number` | minimum: 1 |
| session_id | 是 | `string` |  |
| checkpoint_ref | 是 | `Schemas["CheckpointRef"]` |  |
| checkpoint_generation | 是 | `number` | minimum: 1 |
| impact_digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| expires_at | 是 | `string` | format: "date-time" |
| filesystem_action | 否 | `"keep_current_copy"` | default: "keep_current_copy" |
| working_copy_id | 否 | `(string \| null)` | default: null |
| current_snapshot_id | 否 | `(string \| null)` | default: null |
| comparison_snapshot_id | 否 | `(string \| null)` | default: null |
| comparison_kind | 是 | `"run_baseline" \| "copy_baseline" \| "no_workspace"` |  |
| changed_paths | 否 | `Array<string>` |  |
| prior_operation_ids | 否 | `Array<string>` |  |
| warnings | 否 | `Array<string>` |  |

## RunResume

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `number` | minimum: 1 |
| expected_generation | 是 | `number` | minimum: 1 |
| action | 是 | `"continue" \| "replay"` |  |
| checkpoint_ref | 是 | `Schemas["CheckpointRef"]` |  |
| resume_values | 否 | `Schemas["JsonObject"]` |  |
| preview_id | 否 | `Schemas["Id"]` |  |
| impact_digest | 否 | `Schemas["Digest"]` |  |

## RunSnapshot

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| snapshot_version | 是 | `number` | minimum: 1 |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |
| run | 是 | `Schemas["Run"]` |  |
| messages | 是 | `Array<Schemas["Message"]>` |  |
| approvals | 是 | `Array<Schemas["Approval"]>` |  |
| invocations | 是 | `Array<Schemas["Invocation"]>` |  |
| checkpoint_sync | 是 | `"unverified" \| "confirmed" \| "mismatch"` |  |
| page_links | 是 | `{ [key: string]: string }` |  |
| questions | 是 | `Array<Schemas["RunQuestion"]>` |  |
| inputs | 是 | `Array<Schemas["RunInput"]>` |  |

## RunPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Run"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## Reducer

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"replace" \| "merge_disjoint" \| "unique_by_id"` |  |
| id_field | 否 | `string` | default: "id" |

## RunEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| awaiting_children | 否 | `boolean` | 区分等待后台子任务和无状态变化的运行心跳。 |
| status | 是 | `Schemas["RunStatus"]` |  |
| reason | 否 | `(string \| null)` |  |
| version | 是 | `number` | minimum: 1 |

## RunEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"run.created" \| "run.status" \| "run.finished"` |  |
| payload | 是 | `Schemas["RunEventPayload"]` |  |

## RecoveryEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| operation_ids | 是 | `Array<Schemas["Id"]>` |  |
| reason | 是 | `string` |  |
| available_actions | 是 | `Array<"reconcile" \| "resume" \| "abort">` |  |

## RecoveryEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"recovery.required"` |  |
| payload | 是 | `Schemas["RecoveryEventPayload"]` |  |

## RunRecoveryChangedEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| operation_id | 是 | `Schemas["Id"]` |  |
| operation_version | 是 | `number` | minimum: 1 |
| operation_generation | 是 | `number` | 签发原操作的运行代次。; minimum: 1 |
| status | 是 | `"unknown" \| "succeeded" \| "not_started" \| "failed"` |  |
| source | 是 | `"user" \| "executor"` |  |

## RunRecoveryChangedEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"run.recovery.changed"` |  |
| payload | 是 | `Schemas["RunRecoveryChangedEventPayload"]` |  |

## RunQuestion

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| run_id | 是 | `Schemas["Id"]` |  |
| generation | 是 | `number` | minimum: 1 |
| status | 是 | `"pending" \| "answer_received" \| "answered" \| "superseded" \| "cancelled"` |  |
| prompt | 是 | `string` |  |
| input_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| reason | 是 | `string` |  |
| input_id | 否 | `(Schemas["Id"] \| null)` |  |

## RunQuestionPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["RunQuestion"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## RunInputPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["RunInput"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## RecordedFileChange

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| kind | 是 | `"add" \| "modify" \| "delete"` |  |
| before_hash | 否 | `(string \| null)` |  |
| after_hash | 否 | `(string \| null)` |  |
| before_artifact_id | 否 | `(string \| null)` |  |
| after_artifact_id | 否 | `(string \| null)` |  |
| continuous | 否 | `boolean` | default: true |
| added_lines | 否 | `(number \| null)` |  |
| deleted_lines | 否 | `(number \| null)` |  |
| line_stats_unavailable | 否 | `(string \| null)` |  |

## RunChanges

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| status | 是 | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |
| revision | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| files | 是 | `Array<Schemas["RecordedFileChange"]>` |  |
| total | 是 | `number` | minimum: 0 |
| next_offset | 否 | `(number \| null)` |  |
| unknown_operations | 否 | `number` | default: 0; minimum: 0 |
| active_operations | 否 | `number` | default: 0; minimum: 0 |


</details>

<details>
<summary>V · 7</summary>

## ValidationResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| valid | 是 | `boolean` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |
| compiled_graph_digest | 否 | `(Schemas["Digest"] \| null)` |  |
| capabilities | 否 | `Schemas["JsonObject"]` |  |

## VerificationSettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 否 | `boolean` | default: true |
| automatic | 否 | `boolean` | default: true |
| max_repairs | 否 | `number` | default: 3; minimum: 0; maximum: 3 |
| checks | 否 | `Array<Schemas["VerificationCheck"]>` | maxItems: 32 |

## VerificationCheck

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| outcome_requirements | 否 | `Array<Schemas["OutcomeRequirement"]>` | maxItems: 40 |
| coverage_requirements | 否 | `Array<Schemas["CoverageRequirement"]>` | maxItems: 12 |
| name | 是 | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| executor | 否 | `"command" \| "worker"` | default: "worker" |
| template_ref | 否 | `(string \| null)` | default: null |
| command | 否 | `(Schemas["CommandInput"] \| null)` | default: null |
| stage | 是 | `"test" \| "review" \| "lint"` |  |
| instructions | 是 | `string` | minLength: 1; maxLength: 32768 |
| paths | 否 | `Array<string>` | maxItems: 256 |
| requires_process | 否 | `boolean` | default: false |
| required | 否 | `boolean` | default: true |
| enabled | 否 | `boolean` | default: true |

## VerificationReport

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| user_answer | 否 | `(string \| null)` | 用用户的语言简述本项结果和具体限制，不代替整体交付结论。机器标识、回执清单和详细发现保存到其他字段。答复文本不作验收证据。; default: null |
| status | 是 | `"passed" \| "failed" \| "blocked" \| "skipped"` |  |
| summary | 是 | `string` | 协调方的简短判断和重要覆盖限制。分项证据写入 acceptance_items，可处理的缺陷写入 findings，避免重复清单、日志和原文。; minLength: 1; maxLength: 32768 |
| findings | 是 | `Array<string>` | 影响必需结果的可修复缺陷，含证据和路径。已完成项放在 acceptance_items，非阻塞限制写入 summary。没有缺陷时无需填写内容。; maxItems: 64 |
| affected_paths | 是 | `Array<string>` | maxItems: 256 |
| dependency_paths | 是 | `Array<string>` | maxItems: 1024 |
| process_ids | 是 | `Array<string>` | 支持结论的受管进程回执。通过项只引用已完成且成功的检查。已纠正的测试故障写在摘要中，不得隐去未解决的相关失败。; maxItems: 256 |
| acceptance_items | 否 | `Array<Schemas["AcceptanceEvidence"]>` | 各项结果的证据，保留实际依赖和进程 ID，以便局部修复后复用。每项说明一次，不重复整体摘要，不额外申请智能体或测试层次。; maxItems: 64 |

## VertexOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| project | 是 | `string` | pattern: "^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$" |
| location | 是 | `string` | pattern: "^[a-z0-9][a-z0-9-]{0,62}$" |
| api_version | 否 | `"v1" \| "v1beta1"` | default: "v1" |

## VerificationPolicy

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| format | 否 | `"zeek.verification-policy/1"` | default: "zeek.verification-policy/1" |
| strategy | 否 | `"standard" \| "goal"` | default: "standard" |
| revision | 否 | `number` | default: 1; minimum: 1 |
| source_id | 否 | `(string \| null)` | default: null |

## VerificationPolicyTarget

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| development_id | 是 | `string` | minLength: 1 |
| expected_revision | 是 | `number` | minimum: 0 |


</details>

<details>
<summary>U · 9</summary>

## UserInput

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| content_blocks | 是 | `Array<Schemas["InputBlock"]>` | minItems: 1 |
| attachments | 否 | `Array<Schemas["Id"]>` | default: []; uniqueItems: true |
| mentioned_agents | 否 | `Array<string>` | 回合和跟进指令强制指定的专家引用。回答问题时不能新增专家。; default: []; uniqueItems: true |
| selected_skill_ids | 否 | `Array<string>` | 主 Agent 处理此输入前明确要求加载的技能资源 ID。; uniqueItems: true |

## Usage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| cache_read_tokens | 否 | `(number \| null)` | input_tokens 中报告的缓存读取量。不可用时省略。 |
| cache_creation_tokens | 否 | `(number \| null)` | input_tokens 中报告的缓存写入量。不可用时省略。 |
| reasoning_tokens | 否 | `(number \| null)` | output_tokens 中报告的推理量。不可用时省略。 |
| input_tokens | 否 | `(number \| null)` |  |
| output_tokens | 否 | `(number \| null)` |  |
| total_tokens | 否 | `(number \| null)` |  |
| cost_amount | 否 | `(number \| null)` |  |
| currency | 否 | `(string \| null)` |  |
| estimated | 是 | `boolean` |  |
| source | 是 | `"provider" \| "local_estimate" \| "unavailable"` |  |

## UsageSubtotal

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| known_sum | 是 | `number` | minimum: 0 |
| reported_requests | 是 | `number` | minimum: 1 |

## UsageBreakdown

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| requests | 是 | `number` | minimum: 0 |
| input_tokens | 是 | `(number \| null)` |  |
| output_tokens | 是 | `(number \| null)` |  |
| total_tokens | 是 | `(number \| null)` |  |
| cache_read_tokens | 是 | `(number \| null)` |  |
| cache_creation_tokens | 是 | `(number \| null)` |  |
| reasoning_tokens | 是 | `(number \| null)` |  |
| partial_usage | 否 | `{ [key: string]: Schemas["UsageSubtotal"] }` |  |

## UserOutcome

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| requirement | 是 | `string` | 在阅读实现测试前根据用户要求提取的一项独立可核实结果。所需界面和操作分别列项。; minLength: 1; maxLength: 1024 |
| kind | 是 | `"behavior" \| "touch" \| "navigation" \| "editing" \| "transaction" \| "data_semantics" \| "backup_restore" \| "appearance" \| "documentation"` | touch 检查实际触屏操作和可见结果，navigation 从入口到达指定视图，editing 修改已有字段后重新打开，transaction 核对提交后的余额或记录。编辑和交易分开检查。data_semantics 校验合法类型下的非法值和有效边界，backup_restore 从浏览器 JSON 备份恢复损坏的本地记录，appearance 检查渲染布局，documentation 检查文档，behavior 表示其他实际执行行为。 |
| viewports | 是 | `Array<"desktop" \| "narrow">` | 电脑和手机界面分别使用 desktop 和 narrow，各自形成独立要求。与布局无关时留空。; maxItems: 2 |
| persistent | 是 | `boolean` | 保存的进度、编辑字段或提交结果是否必须在刷新后保留。 |

## UnknownOperationReference

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `Schemas["Id"]` |  |
| created_at | 是 | `string` | format: "date-time" |
| version | 是 | `number` | minimum: 1 |
| generation | 是 | `number` | minimum: 1 |
| action_digest | 是 | `Schemas["Digest"]` |  |
| tool | 否 | `string \| null` | default: null |

## UnknownOperationPage

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength: 1 |
| has_running_operations | 否 | `boolean` | 原生操作或其所属进程仍在运行，暂不能继续。; default: false |
| items | 是 | `Array<Schemas["UnknownOperationReference"]>` |  |
| next_cursor | 否 | `string \| null` | default: null |

## UsageEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| model_ref | 否 | `(string \| null)` | 本次尝试配置的模型。非模型尝试或无元数据时为 null。 |
| usage_record_id | 是 | `Schemas["Id"]` |  |
| usage | 是 | `Schemas["Usage"]` |  |
| cumulative | 是 | `boolean` |  |

## UsageEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"token.usage"` |  |
| payload | 是 | `Schemas["UsageEventPayload"]` |  |


</details>

<details>
<summary>F · 13</summary>

## FormatSelection

类型 `"html" \| "markdown" \| "json"`

## ForkPreviewCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | `string` | minLength: 1 |
| expected_message_version | 是 | `number` | minimum: 1 |

## ForkPreview

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength: 1 |
| version | 是 | `number` | default: 1; minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| preview_id | 是 | `string` | minLength: 1 |
| history_prefix_hash | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| requested_message_id | 是 | `string` | minLength: 1 |
| projection_boundary | 是 | `(string \| null)` |  |
| omitted_open_group_ids | 是 | `Array<string>` |  |
| omitted_message_ids | 否 | `Array<string>` |  |
| file_snapshot_ref | 是 | `(string \| null)` |  |
| available_snapshot_ids | 是 | `Array<string>` |  |
| available_snapshots | 否 | `Array<Schemas["FileBoundary"]>` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |
| expires_at | 是 | `string` | format: "date-time" |

## ForkCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| preview_id | 是 | `string` | minLength: 1 |
| history_prefix_hash | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| title | 否 | `string` | default: "" |

## ForkJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"fork"` | default: "fork" |
| session_id | 是 | `string` | minLength: 1 |
| working_copy_id | 是 | `(string \| null)` |  |
| projection_boundary | 是 | `(string \| null)` |  |
| root_path | 否 | `(string \| null)` | default: null |

## FileState

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"file" \| "directory"` |  |
| digest | 否 | `(string \| null)` | default: null |
| byte_length | 否 | `(number \| null)` | default: null |
| executable | 否 | `(boolean \| null)` | default: null |

## ForkSettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| preview_ttl_seconds | 否 | `number` | default: 1800; minimum: 1 |
| max_preview_messages | 否 | `number` | default: 10000; minimum: 1 |
| max_preview_bytes | 否 | `number` | default: 16777216; minimum: 1 |
| max_tree_sessions | 否 | `number` | default: 1000; minimum: 1 |

## FileBoundary

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| snapshot_id | 是 | `string` | minLength: 1 |
| message_id | 是 | `(string \| null)` |  |
| message_version | 是 | `(number \| null)` |  |
| message_ordinal | 是 | `number` | minimum: 0 |
| at_requested_message | 是 | `boolean` |  |
| digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| captured_at | 是 | `string` | format: "date-time" |
| kind | 是 | `"worktree" \| "snapshot"` |  |
| head | 是 | `(string \| null)` |  |
| manifest_artifact_id | 是 | `(string \| null)` |  |
| content_url | 是 | `(string \| null)` |  |

## FileScopeTarget

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"file" \| "subtree"` |  |
| path | 是 | `string` |  |

## FileScopeAllow

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"file" \| "subtree"` |  |
| path | 是 | `string` |  |
| operations | 是 | `Array<"create" \| "write" \| "delete">` | minItems: 1; maxItems: 3 |

## FileChangePreview

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| page | 否 | `(Schemas["ChangeTextPage"] \| null)` |  |
| diff | 否 | `string` | default: "" |
| added_lines | 否 | `(number \| null)` |  |
| deleted_lines | 否 | `(number \| null)` |  |
| binary | 否 | `boolean` | default: false |
| truncated | 否 | `boolean` | default: false |
| omitted_reason | 否 | `("binary" \| "size_limit" \| "line_limit" \| "comparison_limit" \| "metadata_only" \| "snapshot_unavailable" \| "intervening_changes" \| "conflict" \| null)` |  |
| before_artifact_id | 否 | `(string \| null)` |  |
| after_artifact_id | 否 | `(string \| null)` |  |

## FileChangeEventPayload

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| operation_id | 是 | `Schemas["Id"]` |  |
| workspace_id | 是 | `(Schemas["Id"] \| null)` |  |
| status | 是 | `"succeeded" \| "unknown" \| "failed"` |  |

## FileChangeEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"files.changed"` |  |
| payload | 是 | `Schemas["FileChangeEventPayload"]` |  |


</details>

<details>
<summary>L · 2</summary>

## Limits

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| concurrent_runs | 否 | `number` | 每个服务进程的并发运行槽数，超出部分保留在持久队列。; default: 5; minimum: 1 |
| subagents_per_run | 否 | `number` | default: 5; minimum: 1 |
| concurrent_model_requests | 否 | `number` | default: 10; minimum: 1 |
| tool_timeout_seconds | 否 | `number` | default: 120; minimum: 1 |
| event_retention_days | 否 | `number` | default: 7; minimum: 1 |
| checkpoints_per_thread | 否 | `number` | default: 100; minimum: 1 |
| database_backups | 否 | `number` | default: 5; minimum: 1 |

## Loop

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `Schemas["Id"]` |  |
| counter | 是 | `string` | minLength: 1 |
| entry | 是 | `string` | minLength: 1 |
| back_edge | 是 | `Schemas["Edge"]` |  |
| initial | 否 | `0` | default: 0 |
| max_iterations | 是 | `number` | minimum: 1 |
| on_exhausted | 否 | `"pause"` | default: "pause" |


</details>

<details>
<summary>M · 51</summary>

## MemorySettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| automatic_extraction | 否 | `boolean` | default: false |
| extraction_model_ref | 否 | `(string \| null)` |  |
| top_k | 否 | `number` | default: 5; minimum: 1 |
| retrieval_enabled | 否 | `boolean` | default: true |
| embedding_provider_ref | 否 | `(string \| null)` | 服务级引用，指向启用且声明了嵌入模型的用户级服务商。; default: null |

## Message

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 否 | `(Schemas["Id"] \| null)` |  |
| invocation_id | 否 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 否 | `(Schemas["Id"] \| null)` |  |
| role | 是 | `"user" \| "assistant" \| "tool" \| "system" \| "coordinator"` |  |
| agent_name | 否 | `(string \| null)` |  |
| content_blocks | 是 | `Array<Schemas["ContentBlock"]>` |  |
| status | 是 | `"streaming" \| "completed" \| "failed" \| "superseded"` |  |
| source_ids | 否 | `Array<Schemas["Id"]>` |  |
| content_digest | 是 | `Schemas["Digest"]` |  |

## MessageHit

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message | 是 | `Schemas["Message"]` |  |
| snippet | 是 | `string` |  |
| score | 否 | `(number \| null)` |  |

## ModelOutputPerformance

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| duration_ms | 是 | `number` | minimum: 0 |
| first_output_ms | 否 | `(number \| null)` | default: null |
| first_text_ms | 否 | `(number \| null)` | default: null |
| output_tokens | 否 | `(number \| null)` | default: null |
| observed_output_tokens | 否 | `number` | default: 0; minimum: 0 |
| source | 是 | `"provider" \| "local_estimate" \| "unavailable"` |  |

## ModelActivity

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| state | 是 | `"waiting" \| "receiving" \| "retrying"` |  |
| invocation_id | 是 | `string` |  |
| attempt_id | 否 | `(string \| null)` | default: null |
| retry_attempt | 否 | `number` | default: 0; minimum: 0 |
| max_retries | 否 | `number` | default: 0; minimum: 0 |
| reason | 否 | `("timeout" \| "connection" \| "service_unavailable" \| "rate_limited" \| "transient_error" \| null)` | default: null |

## MessagePage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Message"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## MessageHitPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["MessageHit"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## ModelMetadataSource

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"provider" \| "sdk"` |  |
| label | 是 | `string` | minLength: 1 |
| version | 否 | `(string \| null)` | default: null |
| fields | 是 | `Array<string>` |  |

## ModelProfile

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength: 1 |
| context_window_tokens | 是 | `number` | 声明的上下文容量。context_window_kind 区分输入输出共享或独立输入。; minimum: 1 |
| context_window_kind | 否 | `"shared" \| "input"` | 能力未知时按保守的共享窗口处理。; default: "shared" |
| max_output_tokens | 是 | `number` | 模型单次请求支持的最大输出 Token。; minimum: 1 |
| vision | 是 | `boolean` | 用户声明的图片输入能力，覆盖集成的静态元数据。 |
| tool_calling | 是 | `boolean` |  |
| structured_output | 是 | `boolean` |  |
| reasoning | 否 | `boolean` | 用户声明的推理能力，启用思考强度设置前必须声明。; default: false |
| reasoning_effort | 否 | `(string \| null)` | 为模型指定的思考强度，省略时沿用服务商默认值。; default: null |
| reasoning_effort_levels | 否 | `Array<string>` | 用户声明的强度等级，空列表表示未知。; default: []; uniqueItems: true |
| image_media_types | 否 | `Array<string>` |  |
| capability_source | 否 | `"declared" \| "discovered" \| "tested"` |  |

## McpAuthConfig

类型 `({ "type": "none" } \| { "type": "bearer"; "credential_ref": Schemas["Id"] } \| { "type": "oauth2"; "credential_ref"?: (Schemas["Id"] \| null); "scopes"?: Array<string>; "client_id"?: string; "authorization_url"?: string; "token_url"?: string; "pkce"?: true })`

## McpConnectionConfig

类型 `(Schemas["StdioConnectionConfig"] \| Schemas["HttpConnectionConfig"])`

## McpServer

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| name | 是 | `string` |  |
| description | 否 | `string` |  |
| connection | 是 | `Schemas["McpConnectionConfig"]` |  |
| source | 是 | `Schemas["ResourceSource"]` |  |
| enabled | 是 | `boolean` |  |
| authorization_status | 是 | `"not_required" \| "required" \| "pending" \| "authorized" \| "failed"` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## McpServerCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength: 1 |
| description | 否 | `string` |  |
| connection | 是 | `Schemas["McpConnectionConfig"]` |  |
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| enabled | 否 | `boolean` | default: false |

## McpServerPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 否 | `string` | minLength: 1 |
| description | 否 | `string` |  |
| connection | 否 | `Schemas["McpConnectionConfig"]` |  |
| enabled | 否 | `boolean` |  |

## McpConnection

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| server_id | 是 | `Schemas["Id"]` |  |
| session_id | 是 | `Schemas["Id"]` |  |
| execution_context | 是 | `Schemas["ExecutionContext"]` |  |
| status | 是 | `"disconnected" \| "connecting" \| "ready" \| "idle" \| "failed" \| "closing"` |  |
| protocol_version | 否 | `(string \| null)` |  |
| job_id | 否 | `(Schemas["Id"] \| null)` | 持久启动作业，包含连接审批和结果核对。 |
| last_error | 否 | `(Schemas["Diagnostic"] \| null)` |  |

## McpConnectionCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | `Schemas["Id"]` |  |
| execution_context | 是 | `Schemas["ExecutionContext"]` |  |

## McpTool

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| server_id | 是 | `Schemas["Id"]` |  |
| name | 是 | `string` |  |
| qualified_name | 是 | `string` |  |
| description | 否 | `string` |  |
| input_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | 否 | `(Schemas["JsonSchemaDocument"] \| null)` |  |
| enabled | 是 | `boolean` |  |
| catalog_digest | 是 | `Schemas["Digest"]` |  |
| catalog_approved | 是 | `boolean` |  |
| annotations | 否 | `Schemas["JsonObject"]` |  |

## McpToolPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 是 | `boolean` |  |
| catalog_digest | 是 | `Schemas["Digest"]` |  |

## Memory

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| scope | 是 | `"user" \| "workspace"` |  |
| scope_id | 是 | `Schemas["Id"]` |  |
| content | 是 | `string` |  |
| category | 是 | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| confidence | 是 | `number` | minimum: 0; maximum: 1 |
| source_ids | 是 | `Array<Schemas["Id"]>` |  |
| source_digest | 否 | `(Schemas["Digest"] \| null)` |  |
| never_forget | 是 | `boolean` |  |
| status | 是 | `"active" \| "superseded" \| "expired"` |  |
| supersedes | 否 | `(Schemas["Id"] \| null)` |  |

## MemoryCreate

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scope | 否 | `"user" \| "workspace"` |  |
| workspace_id | 否 | `(Schemas["Id"] \| null)` |  |
| session_id | 否 | `(Schemas["Id"] \| null)` |  |
| content | 是 | `string` | minLength: 1 |
| category | 是 | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| never_forget | 否 | `boolean` | default: false |

## MemoryPatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| content | 否 | `string` | minLength: 1 |
| category | 否 | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| never_forget | 否 | `boolean` |  |
| status | 否 | `"active" \| "superseded" \| "expired"` |  |

## MemorySearch

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| query | 是 | `string` | minLength: 1 |
| scope | 是 | `"user" \| "workspace"` |  |
| workspace_id | 否 | `(Schemas["Id"] \| null)` |  |
| mode | 否 | `"auto" \| "keyword" \| "semantic"` | default: "auto" |
| limit | 否 | `number` | default: 5; minimum: 1; maximum: 100 |

## MemorySearchResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| mode | 是 | `"keyword" \| "semantic"` |  |
| items | 是 | `Array<{ "memory": Schemas["Memory"]; "score": (number \| null); [key: string]: unknown }>` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |
| usage | 否 | `Schemas["Usage"]` |  |

## ModelPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<(Schemas["ModelProfile"] \| Schemas["DiscoveredModel"])>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## McpServerPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["McpServer"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## McpConnectionPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["McpConnection"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## McpToolPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["McpTool"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## MemoryPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Memory"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## ModelDiscover

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|

## McpToolNode

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"mcp_tool"` |  |
| input_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| bindings | 是 | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | 否 | `Schemas["Permission"]` |  |
| timeout_seconds | 否 | `number` | minimum: 1 |
| on_error | 否 | `Schemas["ErrorPolicy"]` |  |
| state_writes | 否 | `Schemas["JsonObject"]` |  |
| server_ref | 是 | `string` | minLength: 1 |
| tool_name | 是 | `string` | minLength: 1 |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |

## MessageDeltaEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | `Schemas["Id"]` |  |
| block_id | 是 | `Schemas["Id"]` |  |
| delta_index | 是 | `number` | minimum: 0 |
| text | 是 | `string` |  |

## MessageDeltaEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"message.delta" \| "reasoning.delta"` |  |
| payload | 是 | `Schemas["MessageDeltaEventPayload"]` |  |

## MessageCompletedEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | `Schemas["Id"]` |  |
| block_id | 否 | `Schemas["Id"]` |  |
| content_digest | 是 | `Schemas["Digest"]` |  |
| message_url | 是 | `string` | format: "uri-reference" |

## MessageCompletedEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"message.completed"` |  |
| payload | 是 | `Schemas["MessageCompletedEventPayload"]` |  |

## MessageFailedEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | `Schemas["Id"]` |  |
| error | 是 | `Schemas["Diagnostic"]` |  |
| effective_attempt_id | 否 | `(Schemas["Id"] \| null)` |  |

## MessageFailedEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"message.failed"` |  |
| payload | 是 | `Schemas["MessageFailedEventPayload"]` |  |

## MemoryEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| memory_id | 是 | `Schemas["Id"]` |  |
| version | 是 | `number` | minimum: 1 |
| action | 是 | `"created" \| "updated" \| "deleted"` |  |
| namespace | 否 | `"coordination"` |  |

## MemoryEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"memory.changed"` |  |
| payload | 是 | `Schemas["MemoryEventPayload"]` |  |

## McpStatusEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| server_id | 是 | `Schemas["Id"]` |  |
| authorization_id | 否 | `Schemas["Id"]` |  |
| tool_id | 否 | `Schemas["Id"]` |  |
| connection_id | 否 | `(Schemas["Id"] \| null)` |  |
| version | 是 | `number` | minimum: 1 |
| status | 是 | `string` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## McpStatusEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `(Schemas["Id"] \| null)` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `(number \| null)` |  |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"mcp.status"` |  |
| payload | 是 | `Schemas["McpStatusEventPayload"]` |  |

## MemoryExtractionJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"memory_extraction"` |  |
| memory_ids | 是 | `Array<Schemas["Id"]>` |  |
| source_digest | 是 | `Schemas["Digest"]` |  |
| usage | 否 | `Schemas["Usage"]` |  |
| diagnostics | 否 | `Array<Schemas["Diagnostic"]>` |  |

## McpConnectionJobResult

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"mcp_connection"` |  |
| connection_id | 是 | `Schemas["Id"]` |  |
| status | 是 | `"ready" \| "disconnected"` | 已核对的历史启动可在断开状态结束，无需重复启动。 |

## ModelDiscoveryJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"model_discovery"` |  |
| provider_id | 是 | `Schemas["Id"]` |  |
| models | 是 | `Array<Schemas["DiscoveredModel"]>` |  |
| diagnostics | 是 | `Array<Schemas["Diagnostic"]>` |  |

## ModulePlan

交付单元。owner_key 单独绑定持久任务。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 由范围和 depends_on 引用的稳定交付单元 ID。; pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| owner_key | 是 | `string` | 固定的原始文件负责人。主智能体使用 main，开发者通过同名 start_agent_task.owner_key 绑定。修订与补修不能转移文件归属。; pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| objective | 是 | `string` | minLength: 1; maxLength: 4096 |
| files | 是 | `Array<string>` | 本模块负责的精确工作区相对文件，含新增测试。使用正斜杠，不允许点号、目录、通配符、绝对路径或 .git。不同所有者不能重叠。声明不授予文件权限。; minItems: 1; maxItems: 256 |
| acceptance_criteria | 是 | `Array<string>` | minItems: 1; maxItems: 64 |
| depends_on | 否 | `Array<string>` | 本模块启动前确需已验收产物的前置模块 ID。依赖必须无环。运行时调用或共享稳定接口本身不构成串行要求。; maxItems: 64 |
| dependency_notes | 否 | `string` | depends_on 非空时须说明前置产物和放行条件。; default: ""; maxLength: 4096 |
| interface_contract | 否 | `string` | 独立开发需要的共享输入、输出和调用或数据约定。; default: ""; maxLength: 4096 |
| parallel_notes | 是 | `string` | 说明哪些工作可以并行、哪些必须等待，避免无依据拆分。; minLength: 1; maxLength: 4096 |

## ModuleRelationship

运行时交互与开发顺序分开，交互可以成环。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| source | 是 | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| target | 是 | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| kind | 是 | `"call" \| "data" \| "shared_state"` |  |
| contract | 是 | `string` | minLength: 1; maxLength: 4096 |

## ModuleVerificationScope

固定模块组合的一项检查，不能自行证明输入范围完整。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| level | 是 | `"module" \| "group" \| "overall"` |  |
| module_ids | 是 | `Array<string>` | 模块检查指定一个模块，组合检查至少两个，必需的整体检查包含全部模块。自动包含模块文件及必要的已验收输入。; minItems: 1; maxItems: 64 |
| requirement_ids | 否 | `Array<string>` | 本检查核验的 plan.requirements 键。每项要求至少绑定一个启用的必需检查，单有指令不足以证明覆盖。; maxItems: 64 |
| relationship_ids | 否 | `Array<string>` | 一同检查的 plan.relationships 标识。每条关系都需要包含两个端点模块且已启用的必需组合或整体检查。; maxItems: 64 |
| input_paths | 否 | `Array<string>` | 检查额外需要的精确工作区相对文件。模块文件已由 module_ids 包含，无需额外文件时省略或使用空数组。用正斜杠，不接受点号、目录或通配符。其他模块的文件须先交付，未指定所有者的文件须在许可视图内。声明不增加权限。; maxItems: 1024 |
| check | 是 | `Schemas["VerificationCheck"]` |  |

## ModulePipelinePlan

批准计划只确定拟议归属，不能授予文件权限。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| design_summary | 是 | `string` | minLength: 1; maxLength: 4096 |
| requirements | 是 | `{ [key: string]: unknown }` | 稳定的需求标识对应可观测的验收条件。通过启用的必需检查中的 scopes.requirement_ids 显式绑定。 |
| modules | 是 | `Array<Schemas["ModulePlan"]>` | minItems: 1; maxItems: 64 |
| relationships | 否 | `Array<Schemas["ModuleRelationship"]>` | 运行期调用、数据与共享状态约定。与开发顺序分开，通过必需的组合或整体检查中的 scopes.relationship_ids 绑定。; maxItems: 128 |
| scopes | 否 | `Array<Schemas["ModuleVerificationScope"]>` | 按实际变更声明检查。允许增量覆盖，缺少模块、要求或关系覆盖会阻止最终验收。一个必需检查可覆盖多个模块。关系检查必须同时包含两个端点。; maxItems: 128 |
| non_goals | 否 | `Array<string>` | maxItems: 64 |

## ModuleDelivery

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| module_id | 是 | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| version | 是 | `number` | minimum: 1 |
| snapshot | 是 | `{ [key: string]: unknown }` |  |
| dependency_versions | 否 | `{ [key: string]: unknown }` |  |
| status | 否 | `"delivered" \| "accepted" \| "stale"` | default: "delivered" |
| summary | 是 | `string` | minLength: 1; maxLength: 32768 |
| publication_key | 是 | `string` | minLength: 1; maxLength: 512 |
| owner_epoch | 否 | `(number \| null)` |  |

## ModuleCheckRecord

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scope_id | 是 | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| fingerprint | 是 | `string` | minLength: 1; maxLength: 512 |
| snapshot | 是 | `{ [key: string]: unknown }` |  |
| module_versions | 是 | `{ [key: string]: unknown }` |  |
| status | 否 | `"queued" \| "passed" \| "failed" \| "blocked" \| "stale"` | default: "queued" |
| task_id | 否 | `(string \| null)` |  |
| observed_task_revision | 否 | `number` | default: 0; minimum: 0 |
| run_id | 是 | `string` | minLength: 1; maxLength: 512 |
| report | 否 | `(Schemas["VerificationReport"] \| null)` |  |
| receipts | 否 | `Array<{ [key: string]: unknown }>` | maxItems: 256 |
| attempts | 否 | `number` | default: 0; minimum: 0 |
| recovery_context_digest | 否 | `(string \| null)` |  |
| retained_process_ids | 否 | `Array<string>` | maxItems: 256 |
| policy_blocked | 否 | `boolean` | default: false |

## ModuleRepairBatch

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength: 1; maxLength: 512 |
| module_ids | 是 | `Array<string>` | minItems: 1; maxItems: 64 |
| scope_ids | 是 | `Array<string>` | minItems: 1; maxItems: 128 |
| feedback | 是 | `string` | minLength: 1; maxLength: 32768 |
| dispatched | 否 | `Array<string>` | maxItems: 64 |
| fingerprint | 是 | `string` | minLength: 1; maxLength: 512 |
| issue_fingerprint | 否 | `(string \| null)` |  |
| check_fingerprints | 否 | `{ [key: string]: unknown }` |  |
| remaining_criteria | 否 | `(Array<string> \| null)` | default: null |
| strategy_adjustment | 否 | `boolean` | default: false |

## ModulePipelineState

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| plan | 是 | `Schemas["ModulePipelinePlan"]` |  |
| revision | 否 | `number` | default: 1; minimum: 1 |
| baseline_snapshot | 是 | `{ [key: string]: unknown }` |  |
| owners | 否 | `{ [key: string]: unknown }` |  |
| deliveries | 否 | `{ [key: string]: unknown }` |  |
| publication_receipts | 否 | `{ [key: string]: Schemas["ModuleDelivery"] }` |  |
| checks | 否 | `{ [key: string]: unknown }` |  |
| repair_limit | 否 | `(number \| null)` | default: 3 |
| repair_batches | 否 | `Array<Schemas["ModuleRepairBatch"]>` |  |
| repair_requests | 否 | `{ [key: string]: string }` |  |


</details>

<details>
<summary>T · 9</summary>

## ToolPermissionSettings

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| automatic_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "workspace_full" |
| max_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "full" |
| allowed_tools | 否 | `(Array<string> \| null)` | default: null; uniqueItems: true |

## Turn

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| session_id | 是 | `Schemas["Id"]` |  |
| ordinal | 是 | `number` | minimum: 1 |
| status | 是 | `"queued" \| "active" \| "completed" \| "failed" \| "cancelled"` |  |
| input | 是 | `Schemas["UserInput"]` |  |
| effective_run_id | 是 | `(Schemas["Id"] \| null)` |  |

## TurnCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default: null |
| verification_policy_target | 否 | `(Schemas["VerificationPolicyTarget"] \| null)` | default: null |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | 新受理任务的初始策略，已有任务使用带版本的 Goal 控制。; default: null |
| input | 是 | `Schemas["UserInput"]` |  |
| model_ref | 否 | `(string \| null)` |  |
| busy_action | 否 | `"reject" \| "queue"` | default: "queue" |
| development_action | 否 | `"auto" \| "new" \| "continue"` | default: "auto" |
| development_id | 否 | `(string \| null)` | default: null |

## TurnRetry

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| retry_of_run_id | 是 | `Schemas["Id"]` |  |
| model_ref | 否 | `(string \| null)` |  |

## TurnPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Turn"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## ToolCallDeltaEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 否 | `Schemas["Id"]` |  |
| block_id | 否 | `Schemas["Id"]` |  |
| tool_call_id | 是 | `Schemas["Id"]` |  |
| operation_id | 否 | `(Schemas["Id"] \| null)` |  |
| tool_name | 是 | `string` |  |
| delta_index | 是 | `number` | minimum: 0 |
| arguments_delta | 是 | `string` |  |
| arguments_reset | 否 | `boolean` | 为真时替换保存的参数文本，否则追加 arguments_delta。; default: false |
| source | 否 | `"stream" \| "final"` | 原生增量输出或由已完成的模型输出补齐的内容。 |

## ToolCallDeltaEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"tool_call.delta"` |  |
| payload | 是 | `Schemas["ToolCallDeltaEventPayload"]` |  |

## ToolExecutionEventPayload

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| tool_call_id | 是 | `Schemas["Id"]` |  |
| operation_id | 是 | `(Schemas["Id"] \| null)` | 只读工具或登记有副作用的操作前已被拒绝的调用取 null。 |
| tool_name | 是 | `string` |  |
| status | 是 | `"not_started" \| "running" \| "succeeded" \| "failed" \| "unknown"` |  |
| input | 否 | `Schemas["JsonObject"]` |  |
| output | 否 | `Schemas["JsonValue"]` |  |
| output_artifact_id | 否 | `(Schemas["Id"] \| null)` |  |
| error | 否 | `(Schemas["Diagnostic"] \| null)` |  |

## ToolExecutionEvent

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | `Schemas["Id"]` |  |
| sequence | 是 | `number` | minimum: 1 |
| session_id | 是 | `Schemas["Id"]` |  |
| turn_id | 是 | `(Schemas["Id"] \| null)` |  |
| run_id | 是 | `Schemas["Id"]` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| generation | 是 | `number` | minimum: 1 |
| invocation_id | 是 | `(Schemas["Id"] \| null)` |  |
| attempt_id | 是 | `(Schemas["Id"] \| null)` |  |
| timestamp | 是 | `string` | format: "date-time" |
| type | 是 | `"tool.execution"` |  |
| payload | 是 | `Schemas["ToolExecutionEventPayload"]` |  |


</details>

<details>
<summary>O · 8</summary>

## OutputRate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| invocation_id | 否 | `(string \| null)` | default: null |
| mode | 是 | `"realtime" \| "average"` |  |
| tokens_per_second | 否 | `(number \| null)` | default: null |
| estimated | 是 | `boolean` |  |
| incomplete | 否 | `boolean` | default: false |
| output_tokens | 否 | `(number \| null)` | default: null |
| model_duration_ms | 否 | `number` | default: 0; minimum: 0 |
| model_calls | 否 | `number` | default: 0; minimum: 0 |
| window_ms | 否 | `number` | default: 3000 |
| refresh_ms | 否 | `number` | default: 1000 |
| sampled_at | 是 | `string` | format: "date-time" |
| model_activity | 否 | `(Schemas["ModelActivity"] \| null)` | 实时模型活动，已安排的重试另存于消息历史。; default: null |

## OutcomeRequirement

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | pattern: "^criterion:[a-f0-9]{64}$" |
| requirement | 是 | `string` | minLength: 1; maxLength: 2048 |
| kind | 是 | `"behavior" \| "touch" \| "navigation" \| "editing" \| "transaction" \| "data_semantics" \| "backup_restore" \| "appearance" \| "documentation"` |  |
| viewport | 否 | `"any" \| "desktop" \| "narrow"` | default: "any" |
| persistent | 否 | `boolean` | default: false |

## Operation

额外属性 `true` · 条件 oneOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| run_id | 是 | `(Schemas["Id"] \| null)` |  |
| job_id | 是 | `(Schemas["Id"] \| null)` |  |
| invocation_id | 否 | `(Schemas["Id"] \| null)` |  |
| generation | 否 | `(number \| null)` |  |
| action_digest | 是 | `Schemas["Digest"]` |  |
| normalized_action | 是 | `Schemas["JsonObject"]` |  |
| target | 是 | `Schemas["JsonObject"]` |  |
| execution_context | 是 | `Schemas["ExecutionContext"]` |  |
| status | 是 | `"not_started" \| "running" \| "succeeded" \| "failed" \| "unknown"` |  |
| result | 否 | `Schemas["JsonValue"]` |  |
| edited_from_approval_id | 否 | `string \| null` | 本操作由编辑哪一项已被替换的审批参数产生。 |
| permission_epoch | 否 | `number` | default: 0; minimum: 0 |

## OperationResolution

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 否 | `string \| null` | 准备证据、重放和提交之前核对所提供的数据库代次。; default: null; minLength: 1 |
| expected_version | 是 | `number` | minimum: 1 |
| action_digest | 是 | `Schemas["Digest"]` |  |
| outcome | 是 | `"confirmed_succeeded" \| "confirmed_not_executed" \| "abort"` |  |
| evidence_artifact_ids | 是 | `Array<Schemas["Id"]>` | minItems: 1 |
| result | 否 | `Schemas["JsonValue"]` | 确认成功需提交匹配冻结目标的回执。Gist 与 Git 作业分别使用 ShareJobResult、GitJobResult，核对可见性或分支及预期提交。MCP 必须引用本次工具的原生 ToolMessage，交互轮还须提供 input_required 和支持的结果产物。变更应用核对 file_id、applied 状态和含值类型的完整 after_state。进程可显式提交 null 表示未知，否则核对进程、退出码、结束原因、输出、所属快照清单与文件内容。工作副本操作核对路径、摘要、前后快照和产物，目录删除还核对原树摘要和删除项数。外部文件核对根目录、预期内容、写入或编辑结果及前后产物。缺失项须按契约明确标为不可用，已提供的引用始终核验。核对不重新执行操作、不补造快照、不接触当前外部文件。上传证据生成带来源的正式产物，返回值可能不同于输入。无效回执返回 422 并保持未知状态。完整分支条件见 OpenAPI 原文。 |
| note | 是 | `string` | minLength: 1 |

## OperationPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Operation"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## OAuthTokenValue

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| access_token | 是 | `string` | minLength: 1; writeOnly: true |
| refresh_token | 否 | `string` | minLength: 1; writeOnly: true |
| expires_at | 否 | `string` | 必须包含明确时区。未知时省略，不接受 null 或数字时间戳。; format: "date-time" |
| scopes | 否 | `Array<string>` |  |

## OAuthCallbackResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| authorization_id | 是 | `Schemas["Id"]` |  |
| status | 是 | `"authorized" \| "denied" \| "failed"` |  |
| message | 是 | `string` |  |

## OCIOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| compartment_id | 是 | `string` | minLength: 1 |
| dialect | 否 | `"generic" \| "cohere" \| "google" \| "openai" \| "meta"` | default: "generic" |
| auth_mode | 否 | `"api_key" \| "security_token" \| "profile"` | default: "api_key" |
| config_file | 否 | `(string \| null)` | default: null |
| profile | 否 | `string` | default: "DEFAULT"; minLength: 1 |


</details>

<details>
<summary>G · 5</summary>

## Grant

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。; minLength: 1 |
| version | 是 | `number` | minimum: 1 |
| created_at | 是 | `string` | format: "date-time" |
| updated_at | 是 | `string` | format: "date-time" |
| scope | 是 | `Schemas["Scope"]` |  |
| scope_id | 是 | `Schemas["Id"]` |  |
| fingerprint | 是 | `Schemas["Digest"]` |  |
| target | 是 | `Schemas["JsonObject"]` |  |
| execution_context | 是 | `Schemas["ExecutionContext"]` |  |
| source_grant_id | 否 | `(Schemas["Id"] \| null)` |  |
| revoked_at | 是 | `(string \| null)` |  |
| expires_at | 是 | `(string \| null)` |  |

## GitOperationCreate

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| action | 是 | `"commit" \| "push" \| "pull"` |  |
| target | 是 | `string` | 已登记的工作区仓库或工作副本标识。 |
| branch | 是 | `string` | minLength: 1 |
| expected_head | 是 | `string` | minLength: 1 |
| message | 否 | `string` | minLength: 1 |
| remote | 否 | `string` |  |
| force | 否 | `boolean` | default: false |

## GrantPage

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["Grant"]>` |  |
| next_cursor | 是 | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | 是 | `Schemas["Cursor"]` |  |

## GitJobResult

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"git"` |  |
| operation_id | 是 | `Schemas["Id"]` |  |
| head | 是 | `string` |  |
| branch | 是 | `string` |  |
| diagnostics | 否 | `Array<Schemas["Diagnostic"]>` | 执行或恢复 Git 操作时记录的诊断信息。; default: [] |

## GitChangedFile

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| area | 是 | `"staged" \| "unstaged" \| "untracked" \| "conflicted"` |  |
| status | 是 | `string` |  |
| added_lines | 否 | `(number \| null)` |  |
| deleted_lines | 否 | `(number \| null)` |  |
| binary | 否 | `boolean` | default: false |


</details>

<details>
<summary>B · 10</summary>

## BrowserScreenshot

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| step | 是 | `number` | minimum: 0 |
| artifact_id | 是 | `string` | minLength: 1 |
| digest | 是 | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| filename | 是 | `string` | minLength: 1 |
| media_type | 是 | `"image/png" \| "image/jpeg"` |  |

## BrowserReportReference

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` | minLength: 1 |
| generation | 是 | `number` | minimum: 1 |
| process_id | 是 | `string` | minLength: 1 |
| report_artifact_id | 是 | `string` | minLength: 1 |

## BrowserScreenshots

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<Schemas["BrowserScreenshot"]>` |  |

## Binding

类型 `({ "from": string } \| { "value": Schemas["JsonValue"] })`

## BranchNode

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"branch"` |  |
| input_schema | 是 | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | 否 | `Schemas["JsonSchemaDocument"]` |  |
| bindings | 是 | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | 否 | `Schemas["Permission"]` |  |
| timeout_seconds | 否 | `number` | minimum: 1 |
| on_error | 否 | `Schemas["ErrorPolicy"]` |  |
| state_writes | 否 | `Schemas["JsonObject"]` |  |
| rules | 是 | `Array<{ "when": Schemas["JsonObject"]; "to": string }>` | minItems: 1 |
| default_to | 是 | `string` | minLength: 1 |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |

## Breakpoint

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| graph_path | 是 | `Array<string>` |  |
| node_id | 是 | `string` | minLength: 1 |
| when | 是 | `"before" \| "after"` |  |

## BreakpointSet

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| version | 是 | `number` | minimum: 1 |
| breakpoints | 是 | `Array<Schemas["Breakpoint"]>` |  |

## BreakpointsUpdate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| breakpoints | 是 | `Array<Schemas["Breakpoint"]>` |  |

## BehaviorScenario

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| given | 是 | `string` | 具体输入和先前状态，包含边界值。; minLength: 1; maxLength: 2048 |
| when | 是 | `string` | 实际使用的入口与按顺序执行的后续动作。; minLength: 1; maxLength: 2048 |
| then | 是 | `string` | 从需求推导的可观测预期。; minLength: 1; maxLength: 2048 |
| observed | 是 | `string` | 引用执行中实际观测的数值和结果。; minLength: 1; maxLength: 2048 |
| oracle | 是 | `string` | 说明公开契约或业务不变量如何推导期望值。不能用被测实现计算期望。; minLength: 1; maxLength: 2048 |
| assertions | 是 | `Array<Schemas["AssertionReference"]>` | minItems: 1; maxItems: 32 |

## BedrockOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| region | 是 | `string` | pattern: "^[a-z]{2}(?:-[a-z0-9]+)+-\\d+$" |
| base_model_id | 否 | `(string \| null)` | 可选的已知基础模型，用于不透明的推理配置标识，不发起查询。; default: null |


</details>

<details>
<summary>K · 2</summary>

## KeyringCredentialCreate

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `"system_keyring"` |  |
| kind | 是 | `Schemas["CredentialKind"]` |  |
| write_scope | 是 | `Schemas["WriteScope"]` |  |
| label | 否 | `string` |  |
| secret | 是 | `(string \| Schemas["OAuthTokenValue"])` | writeOnly: true |

## KalibrOptions

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| goal | 是 | `string` | minLength: 1 |
| tenant_id | 是 | `string` | minLength: 1 |
| paths | 是 | `{ [key: string]: string }` |  |


</details>

<details>
<summary>N · 1</summary>

## NetworkTarget

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| host | 是 | `string` | 精确 DNS 主机名或 IP 地址。拒绝 URL 和通配符，审查前规范化主机名。; minLength: 1; maxLength: 253 |
| port | 是 | `number` | minimum: 1; maximum: 65535 |
| allow_private | 否 | `boolean` | 显式允许该目标使用私有或回环地址。隔离命令仍须一次性高风险审查。; default: false |


</details>

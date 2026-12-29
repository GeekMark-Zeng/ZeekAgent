---
status: current
reviewed: 2026-12-29
---

# 字段索引 · 546 个模型

[English](api-models.md) · [接口指南](api-reference.zh-CN.md) · [操作目录](operations.zh-CN.md) · [OpenAPI 1.0.0-rc.188](../../../contracts/api/openapi/openapi.json)

按首字母展开，点击类型名查看关联字段。完整约束见 OpenAPI。

[A](#group-a) · [B](#group-b) · [C](#group-c) · [D](#group-d) · [E](#group-e) · [F](#group-f) · [G](#group-g) · [H](#group-h) · [I](#group-i) · [J](#group-j) · [K](#group-k) · [L](#group-l) · [M](#group-m) · [N](#group-n) · [O](#group-o) · [P](#group-p) · [R](#group-r) · [S](#group-s) · [T](#group-t) · [U](#group-u) · [V](#group-v) · [W](#group-w)

<a id="group-a"></a>

<details>
<summary>A · 39</summary>

## `AbsoOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fast_model | 是 | `string` | minLength = 1 |
| slow_model | 是 | `string` | minLength = 1 |

## `AcceptanceEvidence`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| coverage_id | 否 | `("input_types" \| "entity_identity" \| "relationship_integrity" \| "accepted_transition" \| "failure_recovery" \| "saved_backup_recovery" \| "independent_composition" \| null)` | default = null |
| scenario | 否 | [BehaviorScenario](#behaviorscenario) 或 `null` | default = null |
| evidence_kind | 否 | `"execution" \| "inspection"` | 检查方式仅用于源码或文档观察。行为结果需执行。允许不适用时仍须给出实际检查的路径和依据。<br>default = "execution" |
| criterion_id | 否 | `(string \| null)` | 沿用服务签发的 Goal 条件标识及原始要求。<br>default = null |
| failure_origin | 否 | `("product" \| "test_harness" \| null)` | 仅失败项使用。product 表示产品行为有缺陷，test_harness 表示测试数据、选择器或探针有误。证据中说明具体原因。未知来源按保守修复处理，纠正的证据仍须独立核对。<br>default = null |
| obligation_id | 否 | `(string \| null)` | 核对已有测试变更时沿用服务提供的回归义务 ID。说明移除或停用的行为与替代断言，并引用测试路径和实际回执。<br>default = null |
| requirement | 是 | `string` | minLength = 1 · maxLength = 2048 |
| status | 是 | `"passed" \| "failed" \| "blocked"` |  |
| evidence | 是 | `string` | minLength = 1 · maxLength = 4096 |
| dependency_paths | 是 | `Array<string>` | maxItems = 256 |
| process_ids | 否 | `Array<string>` | maxItems = 64 |

## `Agent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| definition | 是 | [AgentDefinition](#agentdefinition) |  |
| source | 是 | [ResourceSource](#resourcesource) |  |
| enabled | 是 | `boolean` |  |
| effective_tools | 是 | `Array<string>` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `AgentCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 是 | [AgentDefinition](#agentdefinition) |  |
| write_scope | 是 | [WriteScope](#writescope) |  |
| enabled | 否 | `boolean` | default = true |

## `AgentDefinition`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength = 1 |
| type | 是 | `"main" \| "sub"` |  |
| description | 否 | `string` | default = "" |
| extends | 否 | `"builtin"` |  |
| system_prompt | 否 | `string` | default = "" |
| model_ref | 否 | `(string \| null)` | default = null |
| tools | 否 | `Array<string>` | uniqueItems = true |
| skills | 否 | `Array<string>` | uniqueItems = true |
| delegation | 否 | [DelegationPolicy](#delegationpolicy) |  |
| permission | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "workspace_full" |

## `AgentNode`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"agent"` |  |
| input_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | 是 | 映射值 [Binding](#binding) |  |
| permission | 否 | [Permission](#permission) |  |
| timeout_seconds | 否 | `integer` | minimum = 1 |
| on_error | 否 | [ErrorPolicy](#errorpolicy) |  |
| state_writes | 否 | [JsonObject](#jsonobject) |  |
| agent_ref | 是 | `string` | minLength = 1 |
| model_ref | 是 | `(string \| null)` |  |
| tools | 是 | `Array<string>` |  |
| prompt | 否 | `string` |  |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |
| write_scope | 否 | [AgentWriteScope](#agentwritescope) |  |

## `AgentPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Agent](#agent) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `AgentPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 否 | [AgentDefinition](#agentdefinition) |  |
| enabled | 否 | `boolean` |  |

## `AgentTask`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| development_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` |  |
| logical_key | 是 | `string` |  |
| managed_by | 否 | `"coordinator" \| "verification"` | default = "coordinator" |
| contract | 是 | [AgentTaskContract](#agenttaskcontract) |  |
| admission_digest | 否 | `(string \| null)` | default = null |
| execution_binding | 否 | `({ [key: string]: unknown } \| null)` | default = null |
| command_check | 否 | `({ [key: string]: unknown } \| null)` | default = null |
| status | 否 | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` | default = "queued" |
| revision | 否 | `integer` | default = 1 |
| execution_epoch | 否 | `integer` | default = 0 |
| baseline_snapshot_id | 否 | `(string \| null)` | default = null |
| invocation_id | 否 | `(string \| null)` | default = null |
| message | 否 | `string` | default = "" |
| result | 否 | `{ [key: string]: unknown }` |  |
| module_inputs | 否 | `{ [key: string]: unknown }` |  |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | 服务受理时冻结的核验深度，不能作为任务授权。<br>default = null |

## `AgentTaskCancel`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_revision | 是 | `integer` | minimum = 1 |
| expected_generation | 是 | `integer` | minimum = 1 |

## `AgentTaskContract`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| title | 是 | `string` | minLength = 1 · maxLength = 160 |
| purpose | 是 | `"analysis" \| "implementation" \| "verification"` |  |
| template_ref | 否 | `(string \| null)` | default = null |
| requested_capabilities | 否 | `(Array<"file_read" \| "file_edit" \| "validation" \| "web_read" \| "artifact_read" \| "skill_read"> \| null)` | default = null |
| task | 是 | `string` | minLength = 1 · maxLength = 32768 |
| context | 否 | `string` | default = "" · maxLength = 32768 |
| acceptance_criteria | 是 | `Array<string>` | minItems = 1 · maxItems = 64 |
| non_goals | 否 | `Array<string>` | maxItems = 64 |
| writable_paths | 否 | `Array<string>` | maxItems = 256 |
| owner_key | 否 | `(string \| null)` | default = null |
| depends_on | 否 | `Array<string>` | maxItems = 64 |
| input_artifact_ids | 否 | `Array<string>` | 上级明确允许的不可变产物输入。正文中出现标识不会授予读取权限。<br>maxItems = 4096 |
| images | 否 | [InputImageBlock](#inputimageblock) 数组 | maxItems = 16 |
| role_brief | 否 | `string` | 仅作任务指导，不能授权或更改策略。<br>default = "" · maxLength = 4096 |
| read_paths | 否 | [FileScopeTarget](#filescopetarget) 数组 或 `null` | 缩小固定输入范围。省略时继承，空数组表示不能读取文件。<br>default = null |

## `AgentTaskMessage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| task_id | 是 | `string` |  |
| sequence | 是 | `integer` |  |
| sender | 是 | `"user" \| "coordinator"` |  |
| kind | 是 | `"clarification" \| "context" \| "guidance"` |  |
| content | 是 | `string` |  |
| created_at | 是 | `string` |  |
| delivered | 否 | `boolean` | default = false |

## `AgentTaskMessageCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_revision | 是 | `integer` | minimum = 1 |
| expected_generation | 是 | `integer` | minimum = 1 |
| client_message_id | 是 | `string` | minLength = 1 · maxLength = 200 |
| kind | 否 | `"clarification" \| "context" \| "guidance"` | default = "context" |
| content | 是 | `string` | minLength = 1 · maxLength = 32768 |

## `AgentTaskMessagePage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [AgentTaskMessage](#agenttaskmessage) 数组 |  |
| cursor | 否 | `integer` | default = 0 |
| next_cursor | 否 | `integer` 或 `null` | default = null |

## `AgentTaskPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [AgentTaskSummary](#agenttasksummary) 数组 |  |

## `AgentTaskSummary`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| development_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` |  |
| logical_key | 是 | `string` |  |
| managed_by | 否 | `"coordinator" \| "verification"` | default = "coordinator" |
| contract | 是 | [AgentTaskContract](#agenttaskcontract) |  |
| admission_digest | 否 | `(string \| null)` | default = null |
| execution_binding | 否 | `({ [key: string]: unknown } \| null)` | default = null |
| command_check | 否 | `({ [key: string]: unknown } \| null)` | default = null |
| status | 否 | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` | default = "queued" |
| revision | 否 | `integer` | default = 1 |
| execution_epoch | 否 | `integer` | default = 0 |
| baseline_snapshot_id | 否 | `(string \| null)` | default = null |
| invocation_id | 否 | `(string \| null)` | default = null |
| message | 否 | `string` | default = "" |
| result | 否 | `{ [key: string]: unknown }` |  |
| module_inputs | 否 | `{ [key: string]: unknown }` |  |
| pending_message_count | 否 | `integer` | default = 0 |
| message_cursor | 否 | `integer` | default = 0 |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | 服务受理时冻结的核验深度，不能作为任务授权。<br>default = null |

## `AgentWriteScope`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| allow | 是 | [FileScopeAllow](#filescopeallow) 数组 | maxItems = 256 |
| deny | 是 | [FileScopeTarget](#filescopetarget) 数组 | maxItems = 256 |

## `Approval`

额外属性 `true` · 条件 oneOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| continuation_job_id | 否 | `(string \| null)` | 继续执行前验证原检查点的持久作业。 |
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| operation_id | 是 | [Id](#id) |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 否 | `integer` 或 `null` |  |
| interrupt_ref | 否 | `(string \| null)` |  |
| request_version | 是 | `integer` | minimum = 1 |
| action_digest | 是 | [Digest](#digest) |  |
| normalized_action | 是 | [JsonObject](#jsonobject) |  |
| target | 是 | [JsonObject](#jsonobject) |  |
| high_risk | 是 | `boolean` |  |
| allowed_decisions | 是 | `Array<"approve" \| "reject" \| "edit">` |  |
| allowed_grant_scopes | 是 | `Array<"none" \| "session" \| "workspace" \| "user">` |  |
| status | 是 | `"pending" \| "approved" \| "rejected" \| "superseded" \| "expired"` |  |
| expires_at | 是 | `(string \| null)` |  |
| editable_tool_name | 否 | `string` 或 `null` | 固定工具名称。编辑时不能替换工具。 |
| editable_args | 否 | `{ [key: string]: unknown } \| null` | 完整可编辑参数，仅在允许编辑时提供。 |
| argument_schema | 否 | `{ [key: string]: unknown } \| null` | edited_args 的冻结 JSON Schema。运行时校验和权限检查仍然生效。 |
| edited_from_approval_id | 否 | `string` 或 `null` | 本次编辑链的上一个审批。 |

## `ApprovalContinuationJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"approval_continuation"` | default = "approval_continuation" |
| run_id | 是 | `string` | minLength = 1 |
| generation | 是 | `integer` | minimum = 1 |
| checkpoint_id | 是 | `string` | minLength = 1 |
| approval_id | 是 | `string` | minLength = 1 |
| approval_version | 是 | `integer` | minimum = 1 |

## `ApprovalDecision`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `integer` | minimum = 1 |
| decision | 是 | `"approve" \| "reject" \| "edit"` |  |
| action_digest | 是 | [Digest](#digest) |  |
| edited_args | 否 | [JsonObject](#jsonobject) 或 `null` |  |
| grant_scope | 否 | `"none" \| "session" \| "workspace" \| "user"` | default = "none" |

## `ApprovalDecisionResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| approval | 是 | [Approval](#approval) |  |
| grant_id | 是 | [Id](#id) 或 `null` |  |
| new_approval_id | 是 | [Id](#id) 或 `null` |  |
| resume_queued | 是 | `boolean` |  |

## `ApprovalEvent`

额外属性 `true` · 条件 oneOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"approval.request" \| "approval.resolved"` |  |
| payload | 是 | [ApprovalEventPayload](#approvaleventpayload) |  |

## `ApprovalEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| approval_id | 是 | [Id](#id) |  |
| request_version | 是 | `integer` | minimum = 1 |
| operation_id | 是 | [Id](#id) |  |
| action_digest | 是 | [Digest](#digest) |  |
| status | 是 | `"pending" \| "approved" \| "rejected" \| "superseded" \| "expired"` |  |

## `ApprovalNode`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"approval"` |  |
| input_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | 是 | 映射值 [Binding](#binding) |  |
| permission | 否 | [Permission](#permission) |  |
| timeout_seconds | 否 | `integer` | minimum = 1 |
| on_error | 否 | [ErrorPolicy](#errorpolicy) |  |
| state_writes | 否 | [JsonObject](#jsonobject) |  |
| prompt | 是 | `string` | minLength = 1 |
| decision_field | 是 | `string` | minLength = 1 |
| on_reject | 否 | `"terminate" \| "pause"` | default = "terminate" |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |

## `ApprovalPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Approval](#approval) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `Artifact`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| digest | 是 | [Digest](#digest) |  |
| media_type | 是 | `string` |  |
| byte_length | 是 | `integer` | minimum = 0 |
| filename | 否 | `(string \| null)` |  |
| status | 是 | `"preparing" \| "ready" \| "unavailable"` |  |
| content_url | 是 | `string` | format = "uri-reference" |
| origin | 是 | [JsonObject](#jsonobject) | 外部文件产物记录 operation_id、run_id 和前后阶段 file_stage，上传核对后的正式产物另有 reconciled_from。快照产物记录 snapshot_id 和 run_id，新记录还用 snapshot_role 区分清单与文件。可选元数据不改变内容摘要。 |

## `ArtifactEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"artifact.created"` |  |
| payload | 是 | [ArtifactEventPayload](#artifacteventpayload) |  |

## `ArtifactEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| artifact_id | 是 | [Id](#id) |  |
| digest | 是 | [Digest](#digest) |  |
| media_type | 是 | `string` |  |
| byte_length | 是 | `integer` | minimum = 0 |

## `ArtifactPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Artifact](#artifact) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `ArtifactRef`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| artifact_id | 是 | [Id](#id) |  |
| digest | 否 | [Digest](#digest) 或 `null` |  |
| media_type | 否 | `string` |  |
| byte_length | 否 | `integer` | minimum = 0 |

## `ArtifactUpload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| file | 是 | `string` | format = "binary" |
| purpose | 否 | `"message" \| "import" \| "evidence"` | default = "message" |
| session_id | 否 | [Id](#id) |  |
| filename | 否 | `string` |  |

## `AssertionReference`

额外属性 `false` · 条件 anyOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| process_id | 是 | `string` | minLength = 1 · maxLength = 256 |
| browser_step | 否 | `integer` 或 `null` | run_browser 调用数组中从零开始的真实 browser_verify_* 断言索引。脚本求值、快照或截图不作断言。已有有效步骤可复用。<br>default = null |
| test_path | 否 | `(string \| null)` | 命令回执输入快照中实际执行的测试源文件。<br>default = null |
| test_name | 否 | `(string \| null)` | 源文件中精确的测试或断言名称。须核对真实输出，单看退出码不足以确认已执行。<br>default = null |

## `Attempt`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| output_performance | 否 | [ModelOutputPerformance](#modeloutputperformance) 或 `null` | 本地最终模型计时与输出测量。未观测时为 null。 |
| model_ref | 否 | `(string \| null)` | 本次尝试配置的模型。非模型尝试或无元数据时为 null。 |
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| run_id | 是 | [Id](#id) |  |
| invocation_id | 否 | [Id](#id) 或 `null` |  |
| parent_attempt_id | 否 | [Id](#id) 或 `null` |  |
| kind | 是 | `"graph" \| "model" \| "tool"` |  |
| attempt_number | 是 | `integer` | minimum = 1 |
| status | 是 | `"running" \| "succeeded" \| "failed" \| "cancelled"` |  |
| error | 否 | [Diagnostic](#diagnostic) 或 `null` |  |

## `AttemptEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"attempt.started" \| "attempt.finished"` |  |
| payload | 是 | [AttemptEventPayload](#attempteventpayload) |  |

## `AttemptEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| model_ref | 否 | `(string \| null)` | 本次尝试配置的模型。非模型尝试或无元数据时为 null。 |
| attempt_id | 是 | [Id](#id) |  |
| kind | 是 | `"graph" \| "model" \| "tool"` |  |
| attempt_number | 是 | `integer` | minimum = 1 |
| status | 是 | `"running" \| "succeeded" \| "failed" \| "cancelled"` |  |
| supersedes_attempt_id | 否 | [Id](#id) 或 `null` |  |

## `AttemptPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Attempt](#attempt) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `Authorization`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| server_id | 是 | [Id](#id) |  |
| status | 是 | `"pending" \| "authorized" \| "denied" \| "failed" \| "expired"` |  |
| authorization_url | 是 | `(string \| null)` |  |
| expires_at | 是 | `string` | format = "date-time" |
| credential_ref | 是 | [Id](#id) 或 `null` |  |
| callback_url | 是 | `string` | 该服务的固定回环回调地址，单次使用的状态值标识本次事务。<br>format = "uri" |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `AuthorizationCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scopes | 否 | `Array<string>` | maxItems = 100 |
| session_id | 否 | [Id](#id) 或 `null` |  |

## `AzureOpenAIOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| api_version | 是 | `string` | pattern = "^\\d{4}-\\d{2}-\\d{2}(?:-preview)?$" |

</details>

<a id="group-b"></a>

<details>
<summary>B · 10</summary>

## `BedrockOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| region | 是 | `string` | pattern = "^[a-z]{2}(?:-[a-z0-9]+)+-\\d+$" |
| base_model_id | 否 | `(string \| null)` | 可选的已知基础模型，用于不透明的推理配置标识，不发起查询。<br>default = null |

## `BehaviorScenario`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| given | 是 | `string` | 具体输入和先前状态，包含边界值。<br>minLength = 1 · maxLength = 2048 |
| when | 是 | `string` | 实际使用的入口与按顺序执行的后续动作。<br>minLength = 1 · maxLength = 2048 |
| then | 是 | `string` | 从需求推导的可观测预期。<br>minLength = 1 · maxLength = 2048 |
| observed | 是 | `string` | 引用执行中实际观测的数值和结果。<br>minLength = 1 · maxLength = 2048 |
| oracle | 是 | `string` | 说明公开契约或业务不变量如何推导期望值。不能用被测实现计算期望。<br>minLength = 1 · maxLength = 2048 |
| assertions | 是 | [AssertionReference](#assertionreference) 数组 | minItems = 1 · maxItems = 32 |

## `Binding`

类型 `({ "from": string } \| { "value": Schemas["JsonValue"] })`

## `BranchNode`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"branch"` |  |
| input_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | 否 | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | 是 | 映射值 [Binding](#binding) |  |
| permission | 否 | [Permission](#permission) |  |
| timeout_seconds | 否 | `integer` | minimum = 1 |
| on_error | 否 | [ErrorPolicy](#errorpolicy) |  |
| state_writes | 否 | [JsonObject](#jsonobject) |  |
| rules | 是 | `Array<{ "when": Schemas["JsonObject"]; "to": string }>` | minItems = 1 |
| default_to | 是 | `string` | minLength = 1 |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |

## `Breakpoint`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| graph_path | 是 | `Array<string>` |  |
| node_id | 是 | `string` | minLength = 1 |
| when | 是 | `"before" \| "after"` |  |

## `BreakpointSet`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| version | 是 | `integer` | minimum = 1 |
| breakpoints | 是 | [Breakpoint](#breakpoint) 数组 |  |

## `BreakpointsUpdate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| breakpoints | 是 | [Breakpoint](#breakpoint) 数组 |  |

## `BrowserReportReference`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` | minLength = 1 |
| generation | 是 | `integer` | minimum = 1 |
| process_id | 是 | `string` | minLength = 1 |
| report_artifact_id | 是 | `string` | minLength = 1 |

## `BrowserScreenshot`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| step | 是 | `integer` | minimum = 0 |
| artifact_id | 是 | `string` | minLength = 1 |
| digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| filename | 是 | `string` | minLength = 1 |
| media_type | 是 | `"image/png" \| "image/jpeg"` |  |

## `BrowserScreenshots`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [BrowserScreenshot](#browserscreenshot) 数组 |  |

</details>

<a id="group-c"></a>

<details>
<summary>C · 51</summary>

## `Capabilities`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| api_version | 是 | `"v1"` |  |
| openapi_version | 否 | `"3.1.0"` |  |
| workflow_node_types | 是 | `Array<"agent" \| "branch" \| "approval" \| "mcp_tool" \| "subgraph">` |  |
| execution_backends | 是 | [ExecutionMode](#executionmode) 数组 |  |
| pty | 是 | `false` |  |
| client_authentication | 是 | `"none"` |  |
| limits | 是 | [Limits](#limits) |  |
| diagnostics | 否 | [Diagnostic](#diagnostic) 数组 |  |
| implemented_operations | 否 | `Array<string>` | 当前服务实现的操作标识，实际后端可用性另行判断。 |

## `CatalogItem`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | [Id](#id) |  |
| name | 是 | `string` |  |
| description | 是 | `string` |  |
| qualified_name | 否 | `string` |  |
| available | 是 | `boolean` |  |
| source | 否 | [ResourceSource](#resourcesource) |  |
| diagnostics | 否 | [Diagnostic](#diagnostic) 数组 | 该发现条目的诊断信息。<br>default = [] |

## `CatalogPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [CatalogItem](#catalogitem) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `ChangeFile`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength = 1 |
| path | 是 | `string` |  |
| old_path | 否 | `(string \| null)` | default = null |
| kind | 是 | `"add" \| "modify" \| "delete" \| "rename" \| "binary"` |  |
| before_hash | 是 | `(string \| null)` |  |
| after_hash | 是 | `(string \| null)` |  |
| binary | 否 | `boolean` | default = false |
| before_state | 是 | [FileState](#filestate) 或 `null` |  |
| after_state | 是 | [FileState](#filestate) 或 `null` |  |
| dependency_file_ids | 否 | `Array<string>` |  |
| diff_artifact_id | 否 | `(string \| null)` | default = null |
| before_artifact_id | 否 | `(string \| null)` | default = null |
| after_artifact_id | 否 | `(string \| null)` | default = null |
| diff_omitted_reason | 否 | `("binary" \| "size_limit" \| "line_limit" \| "metadata_only" \| null)` | default = null |

## `ChangeFilePage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [ChangeFile](#changefile) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `ChangeSet`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength = 1 |
| version | 否 | `integer` | default = 1 · minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| working_copy_id | 是 | `string` |  |
| base_snapshot_id | 是 | `string` |  |
| proposal_snapshot_id | 是 | `string` |  |
| digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| status | 是 | `"ready"` |  |
| file_count | 是 | `integer` | minimum = 0 |

## `ChangeSetCreate`

默认使用当前滚动基线。refresh_target_base 显式捕获原始目录作为新基线，不写入项目文件，不能与 base_snapshot_id 同时使用。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| base_snapshot_id | 否 | `(string \| null)` | default = null |
| refresh_target_base | 否 | `boolean` | default = false |

## `ChangeSetEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"changeset.changed"` |  |
| payload | 是 | [ChangeSetEventPayload](#changeseteventpayload) |  |

## `ChangeSetEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| changeset_id | 是 | [Id](#id) |  |
| version | 是 | `integer` | minimum = 1 |
| digest | 是 | [Digest](#digest) |  |
| status | 是 | `string` |  |

## `ChangeSetJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"changeset"` | default = "changeset" |
| changeset_id | 是 | `string` | minLength = 1 |

## `ChangeSetPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [ChangeSet](#changeset) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `ChangeTextPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| document_id | 是 | `string` |  |
| view | 是 | `"diff" \| "full" \| "before" \| "after"` |  |
| offset | 是 | `integer` | minimum = 0 |
| total_rows | 是 | `integer` | minimum = 0 |
| page_size | 是 | `integer` | minimum = 0 |
| rows | 是 | [ChangeTextRow](#changetextrow) 数组 |  |
| comparison_status | 是 | `"ready" \| "pending" \| "unavailable"` |  |
| change_spans | 否 | `(Array<Array<number>> \| null)` | 可选的第一页变更索引。每项记录从零开始的显示偏移、删除和新增的行数及对应源代码行。<br>default = null |

## `ChangeTextRow`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| number | 是 | `integer` 或 `null` |  |
| content | 是 | `string` |  |
| kind | 是 | `"normal" \| "added" \| "removed" \| "context"` |  |
| continuation | 否 | `boolean` | default = false |
| no_newline | 否 | `boolean` | default = false |

## `Checkpoint`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checkpoint_ref | 是 | [CheckpointRef](#checkpointref) |  |
| recoverable | 是 | `boolean` |  |
| reason | 否 | `(string \| null)` |  |
| superstep | 是 | `integer` | minimum = 0 |
| protected_by | 是 | [Id](#id) 数组 | 持有资源的标识或保留的 retention:<reason> 标记。 |
| source_run_id | 是 | [Id](#id) |  |
| generation | 是 | `integer` | minimum = 1 |
| saved_at | 否 | `(string \| null)` | 检查点写入时间。 |
| turn_number | 否 | `integer` 或 `null` |  |
| task_excerpt | 否 | `(string \| null)` | 当前会话中最初用户回合的限长摘录。 |
| position | 否 | `("context" \| "intent" \| "implementation" \| "coordination" \| "verification" \| "repair" \| "prepare_response" \| "response" \| "conclusion" \| "complete" \| "workflow" \| null)` | 保存执行时记录的位置。 |
| evidence_round | 否 | `integer` 或 `null` |  |
| outcome_counts | 否 | `{ [key: string]: number }` | 该检查点必需复核中记录的分项结论。 |
| changed_paths | 否 | `Array<string>` | 核验记录的工作区相对路径，最多四条。<br>maxItems = 4 |
| changed_path_count | 否 | `integer` | minimum = 0 |
| recorded_nodes | 否 | `Array<string>` | 记录了结果的工作流节点名，最多四个。省略输入和输出。<br>maxItems = 4 |
| recorded_node_count | 否 | `integer` | 该检查点有结果的不同工作流节点数。<br>minimum = 0 |

## `CheckpointCriterion`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| check | 是 | `string` |  |
| requirement | 是 | `(string \| null)` |  |
| evidence | 是 | `(string \| null)` |  |
| reasons | 否 | `Array<string>` | 可选的验收问题说明。只描述已记录的问题，不从作者的佐证中推断原因。 |

## `CheckpointDetails`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | `string` |  |
| source_run_id | 是 | `string` |  |
| checkpoint_id | 是 | `string` |  |
| section | 是 | `"paths" \| "passed" \| "blocked" \| "failed"` |  |
| total | 是 | `integer` | minimum = 0 |
| next_offset | 是 | `integer` 或 `null` |  |
| paths | 是 | `Array<string>` |  |
| items | 是 | [CheckpointCriterion](#checkpointcriterion) 数组 |  |

## `CheckpointEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"checkpoint.confirmed"` |  |
| payload | 是 | [CheckpointEventPayload](#checkpointeventpayload) |  |

## `CheckpointEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checkpoint_ref | 是 | [CheckpointRef](#checkpointref) |  |
| superstep | 是 | `integer` | minimum = 0 |

## `CheckpointPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Checkpoint](#checkpoint) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `CheckpointRef`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| thread_id | 是 | [Id](#id) |  |
| checkpoint_ns | 是 | `string` |  |
| checkpoint_id | 是 | [Id](#id) |  |
| graph_version | 是 | `string` |  |
| config_digest | 是 | [Digest](#digest) |  |

## `CloudflareOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| account_id | 是 | `string` | pattern = "^[a-f0-9]{32}$" |

## `CloudIdentityOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| mode | 是 | `"azure_cli" \| "azure_client_secret" \| "azure_managed_identity" \| "google_adc" \| "google_service_account" \| "aws_profile" \| "aws_keys" \| "databricks_profile" \| "databricks_oauth"` |  |
| sdk_runtime_ref | 否 | `(string \| null)` | default = null |
| tenant_id | 否 | `(string \| null)` | default = null |
| client_id | 否 | `(string \| null)` | default = null |
| profile | 否 | `(string \| null)` | default = null |
| config_path | 否 | `(string \| null)` | default = null |
| credentials_path | 否 | `(string \| null)` | default = null |
| scope | 否 | `(string \| null)` | default = null |
| authority | 否 | `(string \| null)` | default = null |

## `Command`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` |  |
| description | 是 | `string` |  |
| argument_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| available | 是 | `boolean` |  |

## `CommandExecute`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `"model" \| "tree" \| "fork" \| "export" \| "clear" \| "help" \| "agents" \| "skills" \| "mcp" \| "permissions" \| "goal"` |  |
| args | 是 | [JsonObject](#jsonobject) |  |
| session_id | 否 | [Id](#id) 或 `null` |  |
| expected_version | 否 | `integer` | minimum = 1 |

## `CommandInput`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_paths | 否 | `Array<string>` | 命令快照所需的工作区相对文件或目录。整体检查可用点号。仅声明依赖，不扩大权限。<br>maxItems = 256 |
| command | 否 | `(string \| null)` | default = null |
| program | 否 | `(string \| null)` | default = null |
| argv | 否 | `Array<string>` | maxItems = 256 |
| cwd | 否 | `string` | default = "." · minLength = 1 · maxLength = 4096 |
| shell | 否 | `"default" \| "powershell" \| "cmd" \| "bash" \| "sh"` | default = "default" |
| timeout_seconds | 否 | `integer` 或 `null` | default = null |

## `CommandPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Command](#command) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `CommandResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"data" \| "run" \| "job" \| "preview"` |  |
| data | 是 | [JsonValue](#jsonvalue) |  |
| resource_url | 是 | `(string \| null)` |  |

## `CompressionPreview`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| preview_id | 是 | [Id](#id) |  |
| context_version | 是 | `integer` | minimum = 1 |
| source_message_ids | 是 | [Id](#id) 数组 |  |
| summary | 是 | `string` |  |
| tokens_before | 是 | `integer` | minimum = 0 |
| tokens_after | 是 | `integer` | minimum = 0 |
| usage | 否 | [Usage](#usage) |  |
| expires_at | 是 | `string` | format = "date-time" |

## `CompressionResult`

类型 `({ "action": "preview"; "preview": Schemas["CompressionPreview"]; [key: string]: unknown } \| { "action": "apply"; "context": Schemas["Context"]; "effective_at"?: "next_turn" \| "next_model_call"; [key: string]: unknown })`

## `ConfigurationEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"configuration.changed"` |  |
| payload | 是 | [ConfigurationEventPayload](#configurationeventpayload) |  |

## `ConfigurationEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_ids | 否 | [Id](#id) 数组 | resource_kind 为 workspace_profile_checks 时一同检查的工作区。<br>minItems = 1 · maxItems = 200 · uniqueItems = true |
| resource_id | 是 | [Id](#id) |  |
| resource_kind | 是 | `string` |  |
| version | 是 | `integer` | minimum = 1 |
| config_digest | 是 | [Digest](#digest) |  |

## `ContentBlock`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"text" \| "image" \| "reasoning" \| "tool_call" \| "tool_result" \| "artifact"` |  |
| block_id | 否 | [Id](#id) |  |
| text | 否 | `(string \| null)` |  |
| artifact_id | 否 | [Id](#id) 或 `null` |  |
| tool_call_id | 否 | [Id](#id) 或 `null` |  |
| tool_name | 否 | `(string \| null)` |  |
| data | 否 | [JsonValue](#jsonvalue) |  |

## `Context`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| session_id | 是 | [Id](#id) |  |
| invocation_id | 否 | [Id](#id) 或 `null` |  |
| context_epoch | 是 | `integer` | minimum = 0 |
| model_ref | 否 | `(string \| null)` |  |
| message_ids | 是 | [Id](#id) 数组 |  |
| memory_ids | 是 | [Id](#id) 数组 |  |
| skill_names | 是 | `Array<string>` |  |
| usage | 是 | [Usage](#usage) |  |
| max_input_tokens | 是 | `integer` 或 `null` | 本次调用实际可用输入量。共享窗口已扣除预留输出。 |
| context_window_tokens | 否 | `integer` 或 `null` | 实际调用的共享上下文窗口。无法得知容量时为 null。 |
| max_output_tokens | 否 | `integer` 或 `null` | 实际调用的输出上限，包括摘要或意图识别采用的较小上限。 |
| reasoning_effort | 否 | `(string \| null)` | 本次请求的思考强度。null 表示使用默认值或来自旧记录，不能推断服务商内部行为。<br>default = null |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |
| attempt_id | 否 | [Id](#id) 或 `null` |  |
| input_digest | 否 | [Digest](#digest) |  |
| message_sources | 否 | [ContextSource](#contextsource) 数组 |  |
| agent_sources | 否 | [ContextSource](#contextsource) 数组 | 本次输入使用的冻结智能体版本及继承的内置来源版本。 |
| memory_sources | 否 | [ContextSource](#contextsource) 数组 |  |
| skill_sources | 否 | [ContextSource](#contextsource) 数组 | 实际注入该输入的冻结技能版本。<br>default = [] |
| instruction_sources | 否 | [ContextSource](#contextsource) 数组 | 实际采用的 AGENTS.md 指令所在的不可变产物。<br>default = [] |
| estimated_input_tokens | 否 | `integer` 或 `null` | 本地消息 Token 估算，与服务商报告的用量分开。 |
| checkpoint_sources | 否 | [CheckpointRef](#checkpointref) 数组 | default = [] |
| kind | 否 | `"observed" \| "projection"` | 已观测的模型输入，或控制操作显式返回的未来投影。读取接口只返回实际记录。<br>default = "observed" |

## `ContextClear`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_context_version | 是 | `integer` | minimum = 1 |

## `ContextClearResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| context | 是 | [Context](#context) |  |
| effective_at | 是 | `"now" \| "next_turn"` |  |
| source_context_id | 是 | [Id](#id) |  |

## `ContextCompression`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| action | 是 | `"preview" \| "apply"` |  |
| expected_context_version | 是 | `integer` | minimum = 1 |
| preview_id | 否 | [Id](#id) |  |

## `ContextEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"context.changed" \| "context.compressed"` |  |
| payload | 是 | [ContextEventPayload](#contexteventpayload) |  |

## `ContextEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| context_id | 是 | [Id](#id) |  |
| version | 是 | `integer` | minimum = 1 |
| source_message_ids | 否 | [Id](#id) 数组 |  |
| tokens_before | 否 | `integer` 或 `null` |  |
| tokens_after | 否 | `integer` 或 `null` |  |

## `ContextHistoryPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Context](#context) 数组 |  |
| next_version | 是 | `integer` | minimum = 0 |
| has_more | 是 | `boolean` |  |

## `ContextSettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| automatic_compression | 否 | `boolean` | default = true |
| summary_model_ref | 否 | `(string \| null)` | default = null |
| tool_preview_chars | 否 | `integer` | default = 2000 · minimum = 1 |
| preview_ttl_seconds | 否 | `integer` | default = 1800 · minimum = 1 |

## `ContextSource`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | [Id](#id) |  |
| version | 是 | `integer` | minimum = 1 |
| digest | 是 | [Digest](#digest) |  |

## `CoordinationMemory`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength = 1 |
| version | 否 | `integer` | default = 1 · minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| scope | 否 | `"user"` | default = "user" |
| scope_id | 是 | `string` | minLength = 1 |
| content | 是 | `string` |  |
| category | 是 | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| confidence | 是 | `number` | minimum = 0 · maximum = 1 |
| source_ids | 是 | `Array<string>` |  |
| source_digest | 否 | `(string \| null)` |  |
| never_forget | 是 | `boolean` |  |
| status | 是 | `"active" \| "superseded" \| "expired"` |  |
| supersedes | 否 | `(string \| null)` |  |
| basis | 是 | [CoordinationMemoryBasis](#coordinationmemorybasis) |  |
| source_available | 否 | `boolean` | default = true |

## `CoordinationMemoryBasis`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength = 1 |
| input_id | 是 | `string` | minLength = 1 |
| input_revision | 是 | `integer` | minimum = 1 |
| input_digest | 是 | `string` | minLength = 1 |
| start_offset | 是 | `integer` | minimum = 0 |
| end_offset | 是 | `integer` | minimum = 1 |
| strength | 是 | `"user_statement" \| "user_correction" \| "inferred_experience" \| "confirmed_experience"` |  |
| policy_revision | 否 | `integer` 或 `null` |  |
| report | 否 | [HyperReportReference](#hyperreportreference) 或 `null` |  |

## `CoordinationMemoryPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 |
| items | 是 | [CoordinationMemory](#coordinationmemory) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `CoordinationMemoryReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| supersedes | 否 | `(string \| null)` |  |

## `CoordinationMemoryRevision`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 |
| content | 是 | `string` | minLength = 1 |

## `CoverageRequirement`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `"input_types" \| "entity_identity" \| "relationship_integrity" \| "accepted_transition" \| "failure_recovery" \| "saved_backup_recovery" \| "independent_composition"` |  |
| requirement | 是 | `string` | minLength = 1 · maxLength = 2048 |
| browser_required | 否 | `boolean` | default = false |
| inspection_allowed | 否 | `boolean` | default = false |

## `Credential`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| source | 是 | `"system_keyring" \| "env"` |  |
| kind | 是 | [CredentialKind](#credentialkind) |  |
| label | 否 | `string` |  |
| env_var | 否 | `(string \| null)` |  |
| status | 是 | `"available" \| "system_keyring_unavailable" \| "env_missing" \| "unavailable" \| "revoked"` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `CredentialCreate`

类型 [KeyringCredentialCreate](#keyringcredentialcreate) 或 [EnvironmentCredentialCreate](#environmentcredentialcreate)

## `CredentialKind`

类型 `"provider_api_key" \| "mcp_token" \| "mcp_oauth" \| "search_api_key" \| "github_token"`

## `Cursor`

绑定事件代次或分页快照和查询条件的不透明游标。

类型 `string`

</details>

<a id="group-d"></a>

<details>
<summary>D · 10</summary>

## `DebugState`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checkpoint_ref | 是 | [CheckpointRef](#checkpointref) |  |
| superstep | 是 | `integer` | minimum = 0 |
| next_nodes | 是 | `Array<string>` |  |
| values | 是 | [JsonObject](#jsonobject) |  |
| editable_fields | 是 | `Array<string>` |  |
| debug_capabilities | 是 | `Array<"state" \| "step" \| "node_breakpoints" \| "update">` |  |

## `DebugStep`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `integer` | minimum = 1 |
| expected_generation | 是 | `integer` | minimum = 1 |
| checkpoint_ref | 是 | [CheckpointRef](#checkpointref) |  |

## `DebugUpdate`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `integer` | minimum = 1 |
| expected_generation | 是 | `integer` | minimum = 1 |
| checkpoint_ref | 是 | [CheckpointRef](#checkpointref) |  |
| mode | 是 | `"update" \| "skip"` |  |
| values | 否 | [JsonObject](#jsonobject) |  |
| node_id | 否 | `string` | minLength = 1 |
| replacement_output | 否 | [JsonValue](#jsonvalue) |  |

## `DelegationPolicy`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 否 | `boolean` | default = false |
| template_refs | 否 | `Array<string>` | maxItems = 64 |

## `Development`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness | 否 | [HarnessPolicy](#harnesspolicy) 或 `null` | default = null |
| id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| goal | 是 | `string` | maxLength = 32768 |
| acceptance_criteria | 否 | `Array<string>` |  |
| status | 否 | `"open" \| "active" \| "waiting" \| "paused" \| "completed" \| "cancelled" \| "recovery_required"` | default = "open" |
| revision | 否 | `integer` | default = 1 |
| execution_epoch | 否 | `integer` | default = 0 |
| active_run_id | 否 | `(string \| null)` | default = null |
| created_at | 是 | `string` |  |
| updated_at | 是 | `string` |  |
| completed_at | 否 | `(string \| null)` | default = null |
| baseline_refresh_required | 否 | `boolean` | default = false |
| module_pipeline | 否 | [ModulePipelineState](#modulepipelinestate) 或 `null` | default = null |
| automatic_repair_limit | 否 | `integer` 或 `null` | default = null |
| automatic_repair_receipts | 否 | `Array<string>` | maxItems = 3 |
| verification_policy | 否 | [VerificationPolicy](#verificationpolicy) 或 `null` | default = null |

## `DevelopmentAbandon`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|

## `DevelopmentPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Development](#development) 数组 |  |

## `Diagnostic`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| code | 是 | `string` |  |
| message | 是 | `string` |  |
| path | 否 | `(string \| null)` |  |
| severity | 是 | `"error" \| "warning" \| "info"` |  |
| details | 否 | [JsonObject](#jsonobject) |  |

## `Digest`

规范化内容的 SHA-256。

类型 `string`

## `DiscoveredModel`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"discovered"` |  |
| name | 是 | `string` | minLength = 1 |
| display_name | 否 | `(string \| null)` | default = null |
| created_at | 否 | `(string \| null)` | default = null |
| max_input_tokens | 否 | `integer` 或 `null` | default = null |
| max_output_tokens | 否 | `integer` 或 `null` | default = null |
| context_window_tokens | 否 | `integer` 或 `null` | default = null |
| context_window_kind | 否 | `("shared" \| "input" \| null)` | default = null |
| vision | 否 | `(boolean \| null)` | default = null |
| tool_calling | 否 | `(boolean \| null)` | default = null |
| structured_output | 否 | `(boolean \| null)` | default = null |
| reasoning | 否 | `(boolean \| null)` | default = null |
| reasoning_effort_levels | 否 | `(Array<string> \| null)` | default = null |
| reasoning_effort_default | 否 | `(string \| null)` | default = null |
| image_media_types | 否 | `(Array<string> \| null)` | default = null |
| input_modalities | 否 | `(Array<string> \| null)` | default = null |
| output_modalities | 否 | `(Array<string> \| null)` | default = null |
| metadata_sources | 否 | [ModelMetadataSource](#modelmetadatasource) 数组 |  |
| capability_source | 否 | `"discovered"` | default = "discovered" |
| source | 否 | `"provider"` | default = "provider" |

</details>

<a id="group-e"></a>

<details>
<summary>E · 13</summary>

## `Edge`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| from | 是 | `string` | minLength = 1 |
| to | 是 | `string` | minLength = 1 |

## `EffectiveConfiguration`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| version | 是 | `integer` | minimum = 1 |
| config_digest | 是 | `string` |  |
| effective | 是 | 映射值 [JsonValue](#jsonvalue) |  |
| source_layers | 是 | [ResourceSource](#resourcesource) 数组 |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |
| inherited | 否 | 映射值 [JsonValue](#jsonvalue) |  |
| overrides | 否 | 映射值 [JsonValue](#jsonvalue) |  |

## `EmbeddingProfile`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| base_url | 是 | `string` | format = "uri" |
| model | 是 | `string` | minLength = 1 |
| dimensions | 是 | `integer` | 期望的向量和存储索引宽度，按实际响应校验。<br>minimum = 1 |
| request_dimensions | 否 | `integer` 或 `null` | 可选的 API 维数参数。指定时须等于 dimensions，省略或 null 时不发送。 |
| credential_ref | 否 | [Id](#id) 或 `null` |  |

## `EnvironmentCredentialCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `"env"` |  |
| kind | 是 | [CredentialKind](#credentialkind) |  |
| write_scope | 是 | [WriteScope](#writescope) |  |
| label | 否 | `string` |  |
| env_var | 是 | `string` | pattern = "^[A-Za-z_][A-Za-z0-9_]*$" |

## `ErrorCode`

类型 `"invalid_request" \| "invalid_workflow" \| "invalid_tool_group" \| "node_type_not_supported" \| "local_access_required" \| "permission_denied" \| "origin_rejected" \| "host_rejected" \| "resource_not_found" \| "session_busy" \| "approval_resolved" \| "run_generation_conflict" \| "merge_conflict" \| "idempotency_conflict" \| "event_cursor_expired" \| "snapshot_expired" \| "checkpoint_expired" \| "preview_expired" \| "version_conflict" \| "version_required" \| "capacity_exceeded" \| "dependency_unavailable" \| "system_keyring_unavailable" \| "env_missing" \| "model_capability_unsupported" \| "credential_unavailable" \| "unsupported_media_type" \| "payload_too_large" \| "range_not_satisfiable" \| "operation_result_unknown" \| "dependency_conflict" \| "internal_error"`

## `ErrorPolicy`

类型 `({ "mode": "pause" \| "terminate" } \| { "mode": "skip"; "replacement_output": Schemas["JsonValue"] })`

## `ErrorResponse`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| error | 是 | `{ "code": Schemas["ErrorCode"]; "message": string; "retryable": boolean; "request_id": Schemas["Id"]; "details"?: Schemas["JsonObject"]; [key: string]: unknown }` |  |

## `EventPosition`

本次读取可见的最后一个事件。不能用于授权操作或恢复事件流。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| sequence | 是 | `integer` | minimum = 0 |

## `ExecutionContext`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| mode | 是 | [ExecutionMode](#executionmode) |  |
| environment_id | 否 | [Id](#id) 或 `null` |  |
| working_copy_id | 否 | [Id](#id) 或 `null` |  |
| trusted_host_mcp | 否 | `boolean` | default = false |

## `ExecutionMode`

类型 `"trusted_local" \| "isolated"`

## `ExportJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"export"` |  |
| artifact_id | 是 | [Id](#id) |  |
| format | 是 | [FormatSelection](#formatselection) |  |

## `ExportOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| format | 是 | [FormatSelection](#formatselection) |  |
| include_subagent_details | 否 | `boolean` | default = false |
| include_artifacts | 否 | `boolean` | default = false |
| include_images | 否 | `boolean` | default = false |

## `ExportSettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| max_bytes | 否 | `integer` | default = 67108864 · minimum = 1 |
| gist_file_bytes | 否 | `integer` | default = 1048576 · minimum = 1 |
| gist_total_bytes | 否 | `integer` | default = 5242880 · minimum = 1 |
| gist_max_files | 否 | `integer` | default = 20 · minimum = 1 |
| preview_ttl_seconds | 否 | `integer` | default = 1800 · minimum = 1 |

</details>

<a id="group-f"></a>

<details>
<summary>F · 13</summary>

## `FileBoundary`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| snapshot_id | 是 | `string` | minLength = 1 |
| message_id | 是 | `(string \| null)` |  |
| message_version | 是 | `integer` 或 `null` |  |
| message_ordinal | 是 | `integer` | minimum = 0 |
| at_requested_message | 是 | `boolean` |  |
| digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| captured_at | 是 | `string` | format = "date-time" |
| kind | 是 | `"worktree" \| "snapshot"` |  |
| head | 是 | `(string \| null)` |  |
| manifest_artifact_id | 是 | `(string \| null)` |  |
| content_url | 是 | `(string \| null)` |  |

## `FileChangeEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"files.changed"` |  |
| payload | 是 | [FileChangeEventPayload](#filechangeeventpayload) |  |

## `FileChangeEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| operation_id | 是 | [Id](#id) |  |
| workspace_id | 是 | [Id](#id) 或 `null` |  |
| status | 是 | `"succeeded" \| "unknown" \| "failed"` |  |

## `FileChangePreview`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| page | 否 | [ChangeTextPage](#changetextpage) 或 `null` |  |
| diff | 否 | `string` | default = "" |
| added_lines | 否 | `integer` 或 `null` |  |
| deleted_lines | 否 | `integer` 或 `null` |  |
| binary | 否 | `boolean` | default = false |
| truncated | 否 | `boolean` | default = false |
| omitted_reason | 否 | `("binary" \| "size_limit" \| "line_limit" \| "comparison_limit" \| "metadata_only" \| "snapshot_unavailable" \| "intervening_changes" \| "conflict" \| null)` |  |
| before_artifact_id | 否 | `(string \| null)` |  |
| after_artifact_id | 否 | `(string \| null)` |  |

## `FileScopeAllow`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"file" \| "subtree"` |  |
| path | 是 | `string` |  |
| operations | 是 | `Array<"create" \| "write" \| "delete">` | minItems = 1 · maxItems = 3 |

## `FileScopeTarget`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"file" \| "subtree"` |  |
| path | 是 | `string` |  |

## `FileState`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"file" \| "directory"` |  |
| digest | 否 | `(string \| null)` | default = null |
| byte_length | 否 | `integer` 或 `null` | default = null |
| executable | 否 | `(boolean \| null)` | default = null |

## `ForkCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| preview_id | 是 | `string` | minLength = 1 |
| history_prefix_hash | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| title | 否 | `string` | default = "" |

## `ForkJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"fork"` | default = "fork" |
| session_id | 是 | `string` | minLength = 1 |
| working_copy_id | 是 | `(string \| null)` |  |
| projection_boundary | 是 | `(string \| null)` |  |
| root_path | 否 | `(string \| null)` | default = null |

## `ForkPreview`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength = 1 |
| version | 是 | `integer` | default = 1 · minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| preview_id | 是 | `string` | minLength = 1 |
| history_prefix_hash | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| requested_message_id | 是 | `string` | minLength = 1 |
| projection_boundary | 是 | `(string \| null)` |  |
| omitted_open_group_ids | 是 | `Array<string>` |  |
| omitted_message_ids | 否 | `Array<string>` |  |
| file_snapshot_ref | 是 | `(string \| null)` |  |
| available_snapshot_ids | 是 | `Array<string>` |  |
| available_snapshots | 否 | [FileBoundary](#fileboundary) 数组 |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |
| expires_at | 是 | `string` | format = "date-time" |

## `ForkPreviewCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | `string` | minLength = 1 |
| expected_message_version | 是 | `integer` | minimum = 1 |

## `ForkSettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| preview_ttl_seconds | 否 | `integer` | default = 1800 · minimum = 1 |
| max_preview_messages | 否 | `integer` | default = 10000 · minimum = 1 |
| max_preview_bytes | 否 | `integer` | default = 16777216 · minimum = 1 |
| max_tree_sessions | 否 | `integer` | default = 1000 · minimum = 1 |

## `FormatSelection`

类型 `"html" \| "markdown" \| "json"`

</details>

<a id="group-g"></a>

<details>
<summary>G · 5</summary>

## `GitChangedFile`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| area | 是 | `"staged" \| "unstaged" \| "untracked" \| "conflicted"` |  |
| status | 是 | `string` |  |
| added_lines | 否 | `integer` 或 `null` |  |
| deleted_lines | 否 | `integer` 或 `null` |  |
| binary | 否 | `boolean` | default = false |

## `GitJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"git"` |  |
| operation_id | 是 | [Id](#id) |  |
| head | 是 | `string` |  |
| branch | 是 | `string` |  |
| diagnostics | 否 | [Diagnostic](#diagnostic) 数组 | 执行或恢复 Git 操作时记录的诊断信息。<br>default = [] |

## `GitOperationCreate`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| action | 是 | `"commit" \| "push" \| "pull"` |  |
| target | 是 | `string` | 已登记的工作区仓库或工作副本标识。 |
| branch | 是 | `string` | minLength = 1 |
| expected_head | 是 | `string` | minLength = 1 |
| message | 否 | `string` | minLength = 1 |
| remote | 否 | `string` |  |
| force | 否 | `boolean` | default = false |

## `Grant`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| scope | 是 | [Scope](#scope) |  |
| scope_id | 是 | [Id](#id) |  |
| fingerprint | 是 | [Digest](#digest) |  |
| target | 是 | [JsonObject](#jsonobject) |  |
| execution_context | 是 | [ExecutionContext](#executioncontext) |  |
| source_grant_id | 否 | [Id](#id) 或 `null` |  |
| revoked_at | 是 | `(string \| null)` |  |
| expires_at | 是 | `(string \| null)` |  |

## `GrantPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Grant](#grant) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

</details>

<a id="group-h"></a>

<details>
<summary>H · 156</summary>

## `HarnessPolicy`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| version | 否 | `1 \| 2 \| 3` | default = 1 |
| mode | 是 | `"standard" \| "sim"` |  |
| source | 是 | `"draft" \| "workspace" \| "user" \| "default"` |  |
| disabled | 否 | `Array<"sim_harness" \| "compact_prompts" \| "dynamic_tools" \| "working_context" \| "resource_feedback" \| "automatic_evidence_binding" \| "simplified_execution">` | default = [] |

## `Health`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| status | 是 | `"ok" \| "degraded" \| "unavailable"` |  |
| service_version | 是 | `string` |  |
| storage | 是 | `"ready" \| "unavailable"` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `HttpConnectionConfig`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| transport | 是 | `"streamable_http" \| "sse"` |  |
| url | 是 | `string` | format = "uri" |
| headers | 否 | `{ [key: string]: string }` |  |
| auth | 是 | [McpAuthConfig](#mcpauthconfig) |  |

## `HyperAcceptanceAssignment`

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
| previous_owner | 否 | [HyperRequirementParticipant](#hyperrequirementparticipant) 或 `null` |  |

## `HyperAdoptionCandidate`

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
| run_status | 否 | `"queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "paused" \| "succeeded"` | default = "succeeded" |
| source_version | 是 | `string` |  |

## `HyperAdoptionPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperAdoptionCandidate](#hyperadoptioncandidate) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperAgentPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperAgentSummary](#hyperagentsummary) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperAgentSummary`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| session_title | 是 | `string` |  |
| updated_at | 是 | `string` | format = "date-time" |
| run_id | 是 | `(string \| null)` |  |
| run_status | 是 | `("queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required" \| null)` |  |

## `HyperBrowserObservation`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | [HyperServiceVersion](#hyperserviceversion) |  |
| service_entry | 是 | `string` |  |
| page_digest | 是 | `(string \| null)` |  |
| mount | 是 | `string` |  |
| checks | 是 | [HyperJointCheck](#hyperjointcheck) 数组 |  |

## `HyperCheckSummary`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` |  |
| status | 是 | `"passed" \| "failed" \| "blocked" \| "skipped" \| "missing" \| "stale"` |  |
| required | 是 | `boolean` |  |

## `HyperContextClearReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| context_epoch | 是 | `integer` | minimum = 1 |
| restarted_decisions | 是 | `integer` | minimum = 0 |

## `HyperContextDecision`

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
| input_revision | 是 | `integer` | minimum = 1 |
| requirements_revision | 是 | `integer` | minimum = 1 |
| control_epoch | 是 | `integer` | minimum = 1 |
| context_epoch | 是 | `integer` | minimum = 1 |
| source_count | 是 | `integer` | minimum = 0 |
| prepared_at | 是 | `string` | format = "date-time" |

## `HyperContextEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"hyper.context.recorded"` |  |
| payload | 是 | [HyperContextEventPayload](#hypercontexteventpayload) |  |

## `HyperContextEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength = 1 |
| decision_id | 是 | `string` | minLength = 1 |
| context_epoch | 是 | `integer` | minimum = 1 |

## `HyperContextInputPassages`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_id | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| mode | 是 | `"full" \| "excerpts"` |  |
| original_differs | 否 | `boolean` | default = false |
| items | 是 | [HyperContextPassage](#hypercontextpassage) 数组 |  |
| next_cursor | 否 | `string` 或 `null` |  |

## `HyperContextPassage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| start | 是 | `integer` | minimum = 0 |
| end | 是 | `integer` | minimum = 0 |
| text | 是 | `string` |  |

## `HyperContextSource`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| has_planning_passages | 否 | `boolean` | default = false |
| kind | 是 | `"user_input" \| "workspace_report" \| "delivery" \| "file_handoff" \| "requirement" \| "work_item" \| "memory"` |  |
| resource_id | 是 | `string` |  |
| version | 是 | `integer` | minimum = 1 |
| digest | 是 | `string` |  |
| policy_revision | 是 | `integer` | minimum = 1 |
| included | 是 | `boolean` |  |
| available | 否 | `boolean` | default = true |
| projection_digest | 否 | `(string \| null)` |  |
| label | 否 | `(string \| null)` |  |
| input_id | 否 | `(string \| null)` |  |
| input_revision | 否 | `integer` 或 `null` |  |
| input_digest | 否 | `(string \| null)` |  |
| start_offset | 否 | `integer` 或 `null` |  |
| end_offset | 否 | `integer` 或 `null` |  |
| report | 否 | [HyperReportReference](#hyperreportreference) 或 `null` |  |
| retrieval_method | 否 | `("keyword" \| "semantic" \| null)` |  |

## `HyperContextSources`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperContextSource](#hypercontextsource) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperConversation`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| topic | 否 | `(string \| null)` | 当前主题的简短描述，启用 include_activity 时返回。 |
| unread | 否 | [HyperUnreadMessages](#hyperunreadmessages) 数组 或 `null` | 未读范围，最新在前。启用 include_activity 时返回。 |
| id | 是 | `string` |  |
| title | 是 | `string` |  |
| latest_objective_id | 是 | `(string \| null)` |  |
| objective_count | 是 | `integer` | minimum = 0 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |

## `HyperConversationEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"hyper.conversation.changed"` |  |
| payload | 是 | [HyperConversationEventPayload](#hyperconversationeventpayload) |  |

## `HyperConversationEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| conversation_id | 是 | `string` | minLength = 1 |
| deleted | 否 | `boolean` | 会话及其目标均已退出协调时为真。 |

## `HyperConversationInput`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| planning | 否 | [HyperPlanningReceipt](#hyperplanningreceipt) 或 `null` | 仅在请求摘要、摘要可用且在原目标中可见时返回。 |
| workspace_registrations | 否 | [HyperWorkspaceRegistrationState](#hyperworkspaceregistrationstate) 数组 | 本次输入产生的目录操作，按创建顺序排列。 |
| id | 是 | `string` | minLength = 1 |
| objective_id | 是 | `string` | minLength = 1 |
| text | 是 | `string` |  |
| created_at | 是 | `string` | format = "date-time" |
| inquiry | 否 | [HyperInquiryReceipt](#hyperinquiryreceipt) 或 `null` |  |

## `HyperConversationInputPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperConversationInput](#hyperconversationinput) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperConversationJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"hyper_conversation"` | default = "hyper_conversation" |
| turn_id | 是 | `string` | minLength = 1 |
| model_ref | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| fallback | 否 | [HyperModelFallback](#hypermodelfallback) 或 `null` |  |
| usage | 否 | [Usage](#usage) |  |

## `HyperConversationPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperConversation](#hyperconversation) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperConversationRead`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| objective_id | 否 | `(string \| null)` |  |
| token | 是 | `string` | minLength = 1 · maxLength = 128 |

## `HyperConversationReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| conversation_id | 是 | `string` | minLength = 1 |
| turn_id | 是 | `string` | minLength = 1 |

## `HyperConversationTurn`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| planning | 否 | [HyperPlanningReceipt](#hyperplanningreceipt) 或 `null` | 仅在请求摘要、摘要可用且在原目标中可见时返回。 |
| workspace_registrations | 否 | [HyperWorkspaceRegistrationState](#hyperworkspaceregistrationstate) 数组 | 本次输入产生的目录操作，按创建顺序排列。 |
| reply_to | 否 | [HyperMessageQuote](#hypermessagequote) 或 `null` |  |
| id | 是 | `string` | minLength = 1 |
| conversation_id | 是 | `string` | minLength = 1 |
| text | 是 | `string` |  |
| status | 是 | `"pending" \| "reply" \| "clarify" \| "delegated" \| "failed"` |  |
| created_at | 是 | `string` | format = "date-time" |
| responded_at | 否 | `(string \| null)` |  |
| reply | 否 | `(string \| null)` |  |
| model_ref | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| objective_id | 否 | `(string \| null)` |  |
| input_id | 否 | `(string \| null)` |  |
| activity | 否 | `("queued" \| "running" \| "cancelling" \| null)` |  |

## `HyperConversationTurnPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperConversationTurn](#hyperconversationturn) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperCoordinationJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fallback | 否 | [HyperModelFallback](#hypermodelfallback) 或 `null` |  |
| history_window | 否 | [HyperPlanningWindow](#hyperplanningwindow) 或 `null` |  |
| memory_retrieval | 否 | [HyperMemoryRetrieval](#hypermemoryretrieval) 或 `null` |  |
| kind | 否 | `"hyper_coordination"` | default = "hyper_coordination" |
| objective_id | 是 | `string` | minLength = 1 |
| input_revision | 是 | `integer` | minimum = 1 |
| model_ref | 否 | `(string \| null)` |  |
| plan | 否 | [HyperPlan](#hyperplan) 或 `null` |  |
| reason | 否 | `(string \| null)` |  |
| source_refs | 否 | `Array<string>` |  |
| usage | 否 | [Usage](#usage) |  |

## `HyperDeliveryOutcome`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| peer_evidence | 否 | [HyperWorkspaceEvidence](#hyperworkspaceevidence) 数组 | 其他工作区对这项具体要求的当前答复，每份均已单独核验。 |
| synthesis | 否 | [HyperSynthesis](#hypersynthesis) 或 `null` |  |
| joint_check | 否 | [HyperJointCheck](#hyperjointcheck) 或 `null` |  |
| id | 是 | `string` |  |
| requirement | 是 | `string` |  |
| required | 否 | `boolean` | default = true |
| state | 是 | `"local_verified" \| "joint_verified" \| "evidence_stale" \| "review_required" \| "optional_not_delivered" \| "coordinator_verified"` |  |
| reply | 否 | [HyperReportReference](#hyperreportreference) 或 `null` | default = null |
| check | 否 | `(string \| null)` | default = null |
| verification_summary | 否 | `(string \| null)` | default = null |
| source_citations_verified | 否 | `boolean` | default = false |
| snapshot_digest | 否 | `(string \| null)` | default = null |
| process_ids | 否 | `Array<string>` |  |
| file_version | 否 | [HyperSourceVersion](#hypersourceversion) 或 `null` | default = null |

## `HyperDeliveryOutcomePage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperDeliveryOutcome](#hyperdeliveryoutcome) 数组 |  |
| next_cursor | 是 | `(string \| null)` |  |

## `HyperDeliveryReference`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | `string` |  |
| message_version | 是 | `integer` | minimum = 1 |
| message_digest | 是 | `string` |  |
| verification_status | 是 | `"completed" \| "incomplete" \| "not_applicable"` |  |
| file_count | 是 | `integer` | minimum = 0 |
| user_ended | 否 | `(boolean \| null)` | default = null |

## `HyperDeliveryReporting`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| synthesis | 否 | `Array<string>` |  |
| fields | 否 | `Array<"outcomes" \| "versions" \| "verification" \| "limitations">` |  |
| notes | 否 | `Array<string>` |  |

## `HyperDependencyChange`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| edge_id | 是 | `string` |  |
| rule_id | 是 | `string` |  |
| required_result | 是 | `string` |  |
| supplier | 是 | [HyperRequirementParticipant](#hyperrequirementparticipant) |  |
| recipient | 是 | [HyperRequirementParticipant](#hyperrequirementparticipant) |  |
| previous_supplier | 否 | [HyperRequirementParticipant](#hyperrequirementparticipant) 或 `null` |  |
| previous_edge_id | 否 | `(string \| null)` |  |
| source_report_id | 是 | `string` |  |
| source_report | 否 | [HyperReportReference](#hyperreportreference) 或 `null` |  |

## `HyperDispatchEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"hyper.dispatch.changed"` |  |
| payload | 是 | [HyperDispatchEventPayload](#hyperdispatcheventpayload) |  |

## `HyperDispatchEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength = 1 |
| task_id | 是 | `string` | minLength = 1 |
| state | 是 | `"leased" \| "released"` |  |

## `HyperEpochRequest`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |

## `HyperExecutionCapacity`

所有目标和普通会话共享服务名额。受管排队预留只计一次。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| service_limit | 是 | `integer` | minimum = 1 |
| managed_limit | 是 | `integer` | 应用服务上限后，受管执行的实际限制。<br>minimum = 1 |
| foreground_active | 是 | `integer` | minimum = 0 |
| managed_executing | 是 | `integer` | 包含尚未结算且仍占用名额的工作。<br>minimum = 0 |
| managed_reserved | 是 | `integer` | minimum = 0 |
| available | 是 | `integer` | 同时满足两项上限时还可接收的受管工作量。<br>minimum = 0 |

## `HyperExecutionPreferences`

接收方的偏好，与授权和协调模型分别管理。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default = null |
| model_ref | 否 | `(string \| null)` |  |
| reasoning_effort | 否 | `(string \| null)` |  |
| permission_level | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | default = null |

## `HyperExecutionResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| session_id | 是 | `string` 或 `null` |  |
| status | 是 | `"completed" \| "failed" \| "incomplete"` |  |
| verification_status | 否 | `"completed" \| "incomplete" \| "not_applicable" \| null` | 原始工作区答复的核验状态。旧摘要或无回执时省略。 |
| verification_issue | 否 | `"failed" \| "blocked" \| "stale" \| null` | 工作区回复对应的必要检查未通过、受阻或已失效。会话不可见、原因不明或没有记录时省略。 |

## `HyperExperienceJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"hyper_experience"` | default = "hyper_experience" |
| report_id | 是 | `string` | minLength = 1 |
| proposed | 否 | `integer` | default = 0 · minimum = 0 |
| reason | 否 | `(string \| null)` | default = null |
| usage | 否 | [Usage](#usage) |  |

## `HyperFileHandoff`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| producer_workspace_id | 是 | `string` | minLength = 1 |
| recipient_workspace_id | 是 | `string` | minLength = 1 |
| path | 是 | `string` | minLength = 1 |
| required_result | 否 | `(string \| null)` |  |

## `HyperFileHandoffState`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| producer_workspace_id | 是 | `string` | minLength = 1 |
| recipient_workspace_id | 是 | `string` | minLength = 1 |
| path | 是 | `string` | minLength = 1 |
| required_result | 否 | `(string \| null)` | default = null |
| id | 是 | `string` | minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| status | 是 | `"active" \| "revoked" \| "review_required" \| "superseded"` |  |
| producer_name | 是 | `string` |  |
| recipient_name | 是 | `string` |  |

## `HyperFinalNotice`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| synthesis | 否 | [HyperSynthesis](#hypersynthesis) 或 `null` |  |
| reporting | 否 | [HyperDeliveryReporting](#hyperdeliveryreporting) 或 `null` | default = null |
| id | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| requirements_revision | 是 | `integer` | minimum = 1 |
| outcome_count | 是 | `integer` | minimum = 1 |
| unverified_optional_count | 否 | `integer` | default = 0 · minimum = 0 |
| published_at | 是 | `string` | format = "date-time" |
| joint_reports | 否 | [HyperFinalReport](#hyperfinalreport) 数组 |  |

## `HyperFinalReport`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| process_id | 是 | `string` |  |
| artifact_id | 是 | `string` |  |

## `HyperHandoffFileSource`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` | minLength = 1 |
| session_id | 是 | `string` | minLength = 1 |
| run_id | 是 | `string` | minLength = 1 |
| generation | 是 | `integer` | minimum = 1 |
| message_id | 是 | `string` | minLength = 1 |
| path | 是 | `string` | minLength = 1 |
| digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| revalidated | 是 | `boolean` |  |

## `HyperHandoffReference`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength = 1 |
| path | 是 | `string` | minLength = 1 |
| digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| publication_version | 是 | `integer` | minimum = 1 |

## `HyperInputDelivery`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| continue_from | 否 | [HyperReportReference](#hyperreportreference) 或 `null` |  |
| work_item_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| outcome | 是 | `string` |  |
| session_id | 是 | `(string \| null)` |  |
| state | 是 | `"pending" \| "held" \| "delivered" \| "cancelled" \| "superseded"` |  |
| reason | 否 | `(string \| null)` |  |

## `HyperInputEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"hyper.input.changed"` |  |
| payload | 是 | [HyperInputEventPayload](#hyperinputeventpayload) |  |

## `HyperInputEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| input_id | 是 | `string` | minLength = 1 |
| input_revision | 是 | `integer` | minimum = 1 |

## `HyperInputPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperInputSummary](#hyperinputsummary) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperInputReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| input_id | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| version | 是 | `integer` | minimum = 1 |

## `HyperInputSubmit`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| reply_to | 否 | [HyperMessageQuote](#hypermessagequote) 或 `null` | 可选的消息引用，服务端核对来源是否属于当前会话。 |
| interpretation | 否 | `("conversation" \| null)` |  |
| continue_from | 否 | [HyperReportReference](#hyperreportreference) 或 `null` |  |
| file_handoffs | 否 | [HyperFileHandoff](#hyperfilehandoff) 数组 |  |
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| text | 是 | `string` | minLength = 1 |
| execution_settings | 否 | [HyperExecutionPreferences](#hyperexecutionpreferences) 或 `null` |  |
| new_task_settings | 否 | [HyperExecutionPreferences](#hyperexecutionpreferences) 或 `null` | 通过对话委派新目标时采用的设置。要求启用对话意图识别，与 execution_settings 互斥。 |

## `HyperInputSummary`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| reply_to | 否 | [HyperMessageQuote](#hypermessagequote) 或 `null` |  |
| reporting | 否 | [HyperDeliveryReporting](#hyperdeliveryreporting) 或 `null` | default = null |
| additional_targets_plan_revision | 否 | `integer` 或 `null` | 本条用户原始输入所扩展的活动计划。 |
| workspace_registrations | 否 | [HyperWorkspaceRegistrationState](#hyperworkspaceregistrationstate) 数组 |  |
| profile_edit | 否 | [HyperProfileEdit](#hyperprofileedit) 或 `null` |  |
| inquiry | 否 | [HyperInquiryReceipt](#hyperinquiryreceipt) 或 `null` |  |
| id | 是 | `string` |  |
| issuer_kind | 是 | `"user" \| "coordinator"` |  |
| text | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| delivery_state | 是 | `string` |  |
| deliveries | 否 | [HyperInputDelivery](#hyperinputdelivery) 数组 |  |
| setting_changes | 否 | [HyperTaskSettingsReceipt](#hypertasksettingsreceipt) 数组 | 发送此消息时记录的工单配置决定。 |
| completions | 否 | [HyperFinalNotice](#hyperfinalnotice) 数组 |  |
| execution_settings | 是 | [HyperExecutionPreferences](#hyperexecutionpreferences) 或 `null` |  |
| file_handoffs | 否 | [HyperFileHandoffState](#hyperfilehandoffstate) 数组 |  |
| created_at | 是 | `string` | format = "date-time" |
| planning | 否 | [HyperPlanningReceipt](#hyperplanningreceipt) 或 `null` |  |

## `HyperInquiryReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fallback | 否 | [HyperModelFallback](#hypermodelfallback) 或 `null` |  |
| responded_at | 否 | `(string \| null)` |  |
| dependency_changes | 否 | [HyperDependencyChange](#hyperdependencychange) 数组 |  |
| assignments | 否 | [HyperAcceptanceAssignment](#hyperacceptanceassignment) 数组 |  |
| id | 是 | `string` |  |
| kind | 是 | `"status" \| "review"` |  |
| snapshot | 是 | [HyperProgressSnapshot](#hyperprogresssnapshot) |  |
| status | 是 | `"recorded" \| "queued" \| "running" \| "answered" \| "blocked" \| "superseded"` |  |
| model_ref | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| analysis | 否 | [HyperReviewAdvice](#hyperreviewadvice) 或 `null` |  |
| sources | 否 | [HyperReportReference](#hyperreportreference) 数组 |  |

## `HyperInstructionPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperInstructionReceipt](#hyperinstructionreceipt) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperInstructionReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| source_input_id | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| message_id | 是 | `string` |  |
| message_version | 是 | `integer` | minimum = 1 |
| message_digest | 是 | `string` |  |
| turn_id | 是 | `string` |  |
| text | 是 | `string` |  |
| status | 否 | `"delivered"` | default = "delivered" |
| delivered_at | 是 | `string` | format = "date-time" |
| source_excerpt | 否 | `(string \| null)` | 实际转交给本工单且已经核对的跟进内容。 |
| reply | 否 | [HyperInstructionReply](#hyperinstructionreply) 或 `null` |  |

## `HyperInstructionReply`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |
| message_id | 是 | `string` |  |
| message_version | 是 | `integer` | minimum = 1 |
| message_digest | 是 | `string` |  |
| replied_at | 是 | `string` | format = "date-time" |
| excerpt | 是 | `string` | maxLength = 220 |
| summary | 否 | `(string \| null)` |  |

## `HyperInstructionSource`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| input_id | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| database_epoch | 是 | `string` |  |

## `HyperJointAttempt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |
| process_id | 是 | `string` |  |
| operation_id | 是 | `string` |  |
| snapshot_id | 是 | `string` |  |
| snapshot_digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| report_artifact_id | 是 | `string` |  |
| page_digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| source | 是 | [HyperServiceVersion](#hyperserviceversion) |  |
| check | 是 | [HyperJointCheck](#hyperjointcheck) |  |

## `HyperJointAttemptPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperJointAttempt](#hyperjointattempt) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperJointCheck`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| value_confirmed | 否 | `boolean` | default = false |
| resource_confirmed | 否 | `boolean` | default = false |
| requirement | 是 | `string` |  |
| browser_step | 是 | `integer` | minimum = 0 |
| status | 是 | `"passed" \| "failed"` |  |
| write | 是 | [HyperServiceExchange](#hyperserviceexchange) |  |
| read | 是 | [HyperServiceExchange](#hyperserviceexchange) |  |

## `HyperLatestProgressReport`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| report | 是 | [HyperProgressReportPreview](#hyperprogressreportpreview) 或 `null` |  |

## `HyperMemoryRetrieval`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| provider_id | 是 | `string` |  |
| model | 是 | `string` |  |
| status | 是 | `"searched" \| "unavailable" \| "source_changed"` |  |
| indexed_items | 否 | `integer` | default = 0 · minimum = 0 |
| semantic_hits | 否 | `integer` | default = 0 · minimum = 0 |
| elapsed_ms | 否 | `integer` | default = 0 · minimum = 0 |
| usage | 否 | [Usage](#usage) |  |

## `HyperMessageQuote`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | `string` | minLength = 1 · maxLength = 256 |
| excerpt | 是 | `string` | minLength = 1 · maxLength = 240 |
| objective_id | 否 | `(string \| null)` | 由服务端解析的来源目标。纯聊天消息省略。 |
| source_task_id | 否 | `(string \| null)` | 由服务端为进度汇报确定的工作区工单。 |

## `HyperModelFallback`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| from_model_ref | 是 | `string` | minLength = 1 |
| model_ref | 是 | `string` | minLength = 1 |
| provider_id | 是 | `string` | minLength = 1 |
| provider_name | 否 | `(string \| null)` |  |
| endpoint_ref | 是 | `string` | minLength = 1 |
| reason | 是 | `string` | minLength = 1 |

## `HyperModelPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 否 | `boolean` |  |
| dispatch_enabled | 否 | `boolean` |  |
| max_active_work_items | 否 | `integer` | minimum = 1 |
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| coordinator_model_ref | 否 | `(string \| null)` |  |

## `HyperNotification`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| objective_title | 是 | `string` |  |
| purpose | 是 | `"approval" \| "question" \| "workspace_choice" \| "blocked" \| "stage" \| "final" \| "workspace_report" \| "execution_summary" \| "milestone"` |  |
| subject_id | 是 | `string` |  |
| state | 是 | `"pending" \| "resolved" \| "recorded" \| "unavailable" \| "review_required"` |  |
| semantic_revision | 是 | `integer` | minimum = 1 |
| read_revision | 是 | `integer` | minimum = 0 |
| published_at | 是 | `string` | format = "date-time" |
| source_count | 是 | `integer` | minimum = 0 |
| source | 否 | [HyperNotificationSource](#hypernotificationsource) 或 `null` |  |
| stage_previews | 否 | [HyperNotificationSource](#hypernotificationsource) 数组 | 按需提供绑定到具体版本的会话摘录。<br>maxItems = 3 |
| execution_summary | 否 | [HyperExecutionResult](#hyperexecutionresult) 数组 | 普通工单的执行结果。正式验收另行跟踪。 |

## `HyperNotificationEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"hyper.notification.published" \| "hyper.notification.changed"` |  |
| payload | 是 | [HyperNotificationEventPayload](#hypernotificationeventpayload) |  |

## `HyperNotificationEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 否 | `string` | 通知发生变化时的数据库代次。旧事件可能省略。<br>minLength = 1 · maxLength = 256 |
| objective_id | 是 | `string` | minLength = 1 |
| notification_id | 是 | `string` | minLength = 1 |
| semantic_revision | 是 | `integer` | minimum = 1 |

## `HyperNotificationMember`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| state | 是 | `"pending" \| "resolved" \| "recorded" \| "unavailable" \| "review_required"` |  |
| source | 否 | [HyperNotificationSource](#hypernotificationsource) 或 `null` |  |

## `HyperNotificationPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperNotification](#hypernotification) 数组 |  |
| unread_count | 是 | `integer` | minimum = 0 |
| event_position | 否 | [EventPosition](#eventposition) 或 `null` | 仅在 include_event_position 为真时返回。 |
| reminder_count | 否 | `integer` 或 `null` | 客户端请求按偏好过滤的提醒数时返回。 |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperNotificationPreferences`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| version | 是 | `integer` | minimum = 1 |
| progress_in_conversation | 否 | `boolean` | default = true |
| stage_badge | 否 | `boolean` | default = true |

## `HyperNotificationPreferencesPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| progress_in_conversation | 否 | `boolean` |  |
| stage_badge | 否 | `boolean` |  |

## `HyperNotificationRead`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| semantic_revision | 是 | `integer` | minimum = 1 |

## `HyperNotificationReadReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| notification_id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| read_revision | 是 | `integer` | minimum = 1 |

## `HyperNotificationSource`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"approval" \| "question" \| "message" \| "run" \| "target" \| "working_copy" \| "workspace_report"` |  |
| id | 是 | `string` |  |
| version | 是 | `integer` | minimum = 1 |
| task_id | 否 | `(string \| null)` |  |
| workspace_id | 否 | `(string \| null)` |  |
| workspace_name | 否 | `(string \| null)` |  |
| session_id | 否 | `(string \| null)` |  |
| run_id | 否 | `(string \| null)` |  |
| generation | 否 | `integer` 或 `null` |  |
| label | 否 | `(string \| null)` |  |
| digest | 否 | `(string \| null)` |  |
| report_kind | 否 | `("result" \| "needs_decision" \| null)` |  |
| milestone | 否 | `("checking" \| "rechecking" \| "repairing" \| null)` |  |
| count | 否 | `integer` 或 `null` |  |

## `HyperNotificationSources`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperNotificationMember](#hypernotificationmember) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperObjectiveContext`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| database_epoch | 是 | `string` |  |
| context_epoch | 是 | `integer` | minimum = 1 |
| items | 是 | [HyperContextDecision](#hypercontextdecision) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperObjectiveDetail`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| synthesis | 否 | [HyperSynthesis](#hypersynthesis) 或 `null` |  |
| conversation_id | 否 | `(string \| null)` |  |
| directory_status | 否 | `("queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "created" \| "registered" \| "reused" \| null)` |  |
| restore_id | 否 | `(string \| null)` |  |
| has_reviewed_tasks | 否 | `boolean` | default = false |
| id | 是 | `string` |  |
| title | 是 | `string` |  |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| closure | 是 | `string` |  |
| review_required | 是 | `boolean` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| requirements_revision | 是 | `integer` | minimum = 1 |
| context_epoch | 是 | `integer` | minimum = 1 |
| control_epoch | 是 | `integer` | minimum = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| completion | 否 | [HyperFinalNotice](#hyperfinalnotice) 或 `null` |  |
| unassigned_required | 是 | `integer` | minimum = 0 |
| work_item_count | 是 | `integer` | minimum = 0 |
| planning | 否 | [HyperPlanningReceipt](#hyperplanningreceipt) 或 `null` |  |

## `HyperObjectiveEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"hyper.objective.changed"` |  |
| payload | 是 | [HyperObjectiveEventPayload](#hyperobjectiveeventpayload) |  |

## `HyperObjectiveEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` | minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| intent | 否 | `"active" \| "paused" \| "stopped"` |  |

## `HyperObjectivePage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperObjectiveSummary](#hyperobjectivesummary) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperObjectiveSummary`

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
| input_revision | 是 | `integer` | minimum = 1 |
| requirements_revision | 是 | `integer` | minimum = 1 |
| context_epoch | 是 | `integer` | minimum = 1 |
| control_epoch | 是 | `integer` | minimum = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |

## `HyperPendingSubject`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| version | 是 | `integer` | minimum = 1 |
| label | 否 | `(string \| null)` | default = null |

## `HyperPlan`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| summary | 是 | `string` | minLength = 1 |
| proposals | 是 | [HyperProposal](#hyperproposal) 数组 | minItems = 1 |
| dependencies | 否 | [HyperPlanDependency](#hyperplandependency) 数组 或 `null` |  |
| source_assignments | 否 | [HyperSourceAssignment](#hypersourceassignment) 数组 或 `null` |  |

## `HyperPlanDependency`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| upstream_index | 是 | `integer` | minimum = 0 |
| downstream_index | 是 | `integer` | minimum = 0 |
| required_result | 是 | `string` | minLength = 1 |

## `HyperPlanningRange`

获准输入投影内的半开字符区间。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| start | 是 | `integer` | minimum = 0 |
| end | 是 | `integer` | minimum = 0 |

## `HyperPlanningReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fallback | 否 | [HyperModelFallback](#hypermodelfallback) 或 `null` |  |
| responded_at | 否 | `(string \| null)` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| status | 是 | `"queued" \| "planning" \| "proposed" \| "blocked" \| "held" \| "cancelled" \| "superseded"` |  |
| job_id | 是 | `(string \| null)` |  |
| model_ref | 是 | `(string \| null)` |  |
| provider_name | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| plan | 否 | [HyperPlan](#hyperplan) 或 `null` |  |
| summary | 否 | `(string \| null)` |  |

## `HyperPlanningWindow`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 |
| context_epoch | 是 | `integer` | minimum = 0 |
| sources | 是 | [HyperPlanningWindowSource](#hyperplanningwindowsource) 数组 |  |
| latest_sent_in_full | 否 | `boolean` | default = false |

## `HyperPlanningWindowSource`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_id | 是 | `string` | minLength = 1 |
| input_revision | 是 | `integer` | minimum = 1 |
| projection_digest | 是 | `string` | minLength = 1 |
| read_ranges | 否 | [HyperPlanningRange](#hyperplanningrange) 数组 |  |
| selected_ranges | 否 | [HyperPlanningRange](#hyperplanningrange) 数组 |  |

## `HyperPrerequisite`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| upstream_outcome | 是 | `string` |  |
| upstream_task_id | 是 | `(string \| null)` |  |
| required_result | 是 | `string` |  |
| state | 是 | `"awaiting_workspace" \| "awaiting_delivery" \| "available" \| "read" \| "review_required"` |  |
| handoff | 否 | [HyperHandoffReference](#hyperhandoffreference) 或 `null` |  |

## `HyperPrerequisitePage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperPrerequisite](#hyperprerequisite) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperProfileEdit`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| workspace_version | 是 | `integer` | minimum = 1 |
| action | 是 | `"add" \| "rename" \| "remove"` |  |
| alias | 是 | `string` |  |
| previous_alias | 否 | `(string \| null)` |  |

## `HyperProgressHighlight`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| outcome | 是 | `string` |  |
| activity | 是 | `string` |  |

## `HyperProgressReportPreview`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | 是 | `integer` | minimum = 1 |
| digest | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| task_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |
| excerpt | 是 | `string` | maxLength = 180 |
| created_at | 是 | `string` | format = "date-time" |

## `HyperProgressSnapshot`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| captured_at | 是 | `string` | format = "date-time" |
| plan_revision | 是 | `integer` | minimum = 1 |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| closure | 是 | `"open" \| "completed"` |  |
| review_required | 是 | `boolean` |  |
| unassigned_required | 是 | `integer` | minimum = 0 |
| activities | 是 | `{ [key: string]: number }` |  |
| highlights | 否 | [HyperProgressHighlight](#hyperprogresshighlight) 数组 |  |
| delivery_id | 否 | `(string \| null)` |  |
| delivery_revision | 否 | `integer` 或 `null` |  |
| verified_count | 否 | `integer` 或 `null` |  |

## `HyperProposal`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| outcome | 是 | `string` | minLength = 1 |
| workspace_reference | 是 | `(string \| null)` |  |

## `HyperPurposeDecision`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| decision | 是 | `"accept" \| "ignore"` |  |
| source_id | 是 | `string` | minLength = 1 |
| source_version | 是 | `integer` | minimum = 1 |
| source_digest | 是 | `string` | minLength = 1 |

## `HyperPurposeDecisionReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| suggestion_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| version | 是 | `integer` | minimum = 1 |
| decision | 是 | `"accept" \| "ignore"` |  |
| source_id | 是 | `string` |  |
| decided_at | 是 | `string` | format = "date-time" |

## `HyperPurposeEvidence`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | 是 | `integer` | minimum = 1 |
| digest | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| task_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |
| objective_id | 是 | `string` |  |
| reported_at | 是 | `string` | format = "date-time" |
| summary | 是 | `string` |  |

## `HyperPurposeSuggestion`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| description | 是 | `string` |  |
| source | 是 | [HyperPurposeEvidence](#hyperpurposeevidence) |  |

## `HyperReportReference`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | 是 | `integer` | minimum = 1 |
| digest | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| task_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |

## `HyperRequirement`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| separate_acceptance | 否 | `boolean` | 列出的每个工作区都须独立验收这项要求。<br>default = false |
| peer_evidence | 否 | [HyperWorkspaceEvidence](#hyperworkspaceevidence) 数组 | 其他工作区的单独答复。仅在全部所需证据有效时提供。 |
| last_joint_attempt | 否 | [HyperJointAttempt](#hyperjointattempt) 或 `null` |  |
| id | 是 | `string` |  |
| source_input_id | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| start | 是 | `integer` | minimum = 0 |
| end | 是 | `integer` | minimum = 1 |
| text | 是 | `string` |  |
| required | 否 | `boolean` | default = true |
| owner_task_id | 是 | `(string \| null)` |  |
| participants | 是 | [HyperRequirementParticipant](#hyperrequirementparticipant) 数组 |  |
| state | 是 | `"unassigned" \| "awaiting_workspace" \| "awaiting_evidence" \| "joint_evidence_required" \| "local_verified" \| "joint_verified" \| "evidence_stale" \| "review_required" \| "replaced"` |  |
| replacement_input_id | 否 | `(string \| null)` |  |
| replacement_input_revision | 否 | `integer` 或 `null` |  |
| evidence | 否 | [HyperRequirementEvidence](#hyperrequirementevidence) 或 `null` |  |

## `HyperRequirementEvidence`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 否 | `(string \| null)` | 按当前答复、版本和验收快照解析的所属会话。<br>default = null |
| summary_digest | 否 | `(string \| null)` | default = null |
| joint | 否 | [HyperJointAttempt](#hyperjointattempt) 或 `null` |  |
| task_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |
| snapshot_id | 是 | `string` |  |
| snapshot_digest | 是 | `string` |  |
| message_id | 是 | `string` |  |
| message_version | 是 | `integer` | minimum = 1 |
| message_digest | 是 | `string` |  |
| check | 是 | `string` |  |
| process_ids | 是 | `Array<string>` |  |

## `HyperRequirementPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperRequirement](#hyperrequirement) 数组 |  |
| next_cursor | 是 | `(string \| null)` |  |

## `HyperRequirementParticipant`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| outcome | 是 | `string` |  |
| task_id | 是 | `(string \| null)` |  |
| workspace_id | 是 | `(string \| null)` |  |
| workspace_name | 是 | `(string \| null)` |  |

## `HyperRestoreDecision`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| restore_id | 是 | `string` | minLength = 1 |
| review_digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| remaining_instruction | 是 | `string` | minLength = 1 |
| task_id | 否 | `(string \| null)` | default = null |
| permission_level | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` | default = null |

## `HyperRestoreFile`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| path | 是 | `string` |  |
| backup | 是 | [HyperRestoreFileVersion](#hyperrestorefileversion) 或 `null` |  |
| last_known | 是 | [HyperRestoreFileVersion](#hyperrestorefileversion) 或 `null` |  |
| current_state | 否 | `("matches" \| "changed" \| "missing" \| "unavailable" \| null)` | default = null |

## `HyperRestoreFilePage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperRestoreFile](#hyperrestorefile) 数组 |  |
| next_cursor | 否 | `(string \| null)` | default = null |

## `HyperRestoreFileVersion`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| receipt_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |
| digest | 是 | `(string \| null)` |  |

## `HyperRestoreReview`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| database_epoch | 是 | `string` |  |
| restore_id | 是 | `string` |  |
| restored_at | 是 | `string` | format = "date-time" |
| review_digest | 是 | `(string \| null)` |  |
| comparison | 是 | `"matched" \| "original_unavailable" \| "different_lineage" \| "objective_unavailable" \| "legacy_report"` |  |
| eligibility | 是 | `"new_instruction_allowed" \| "stopped" \| "history_unavailable" \| "execution_recorded" \| "unknown_effects" \| "workspace_changed" \| "scope_changed" \| "requires_reconciliation" \| "dependency_review_required" \| "partially_readmitted" \| "readmitted"` |  |
| backup_intent | 是 | `("active" \| "paused" \| "stopped" \| null)` |  |
| last_known_intent | 是 | `("active" \| "paused" \| "stopped" \| null)` |  |
| backup_input_revision | 是 | `integer` 或 `null` |  |
| last_known_input_revision | 是 | `integer` 或 `null` |  |
| task_count | 是 | `integer` | minimum = 0 |
| items | 否 | [HyperRestoreTaskReview](#hyperrestoretaskreview) 数组 |  |
| next_cursor | 否 | `(string \| null)` | default = null |

## `HyperRestoreTaskFacts`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| workspace_root | 是 | `string` |  |
| workspace_binding | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| workspace_available | 是 | `boolean` |  |
| outcome | 是 | `string` |  |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| management_state | 是 | `string` |  |
| dispatch_state | 是 | `string` |  |
| closure | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| scope_digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| session_id | 否 | `(string \| null)` | default = null |
| run_id | 否 | `(string \| null)` | default = null |
| run_status | 否 | `(string \| null)` | default = null |
| generation | 否 | `integer` 或 `null` | default = null |
| run_count | 是 | `integer` | minimum = 0 |
| succeeded_operations | 是 | `integer` | minimum = 0 |
| unsettled_operations | 是 | `integer` | minimum = 0 |
| unsettled_operation_id | 否 | `(string \| null)` | default = null |
| published_files | 是 | `integer` | minimum = 0 |
| execution_recorded | 是 | `boolean` |  |

## `HyperRestoreTaskReview`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| backup | 是 | [HyperRestoreTaskFacts](#hyperrestoretaskfacts) 或 `null` |  |
| last_known | 是 | [HyperRestoreTaskFacts](#hyperrestoretaskfacts) 或 `null` |  |
| reason | 是 | `"new_instruction_allowed" \| "stopped" \| "history_unavailable" \| "execution_recorded" \| "unknown_effects" \| "workspace_changed" \| "scope_changed" \| "requires_reconciliation" \| "dependency_review_required" \| "partially_readmitted" \| "readmitted"` |  |
| file_count | 否 | `integer` | default = 0 · minimum = 0 |
| permission_ceiling | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` | default = null |
| continued_input_id | 否 | `(string \| null)` | default = null |

## `HyperResumeRequest`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| restore_review | 否 | [HyperRestoreDecision](#hyperrestoredecision) 或 `null` | default = null |

## `HyperReviewAdvice`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| summary | 是 | `string` | minLength = 1 |
| next_steps | 是 | `Array<string>` |  |
| source_numbers | 是 | `Array<number>` | minItems = 1 |

## `HyperReviewJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| fallback | 否 | [HyperModelFallback](#hypermodelfallback) 或 `null` |  |
| memory_retrieval | 否 | [HyperMemoryRetrieval](#hypermemoryretrieval) 或 `null` |  |
| kind | 否 | `"hyper_review"` | default = "hyper_review" |
| objective_id | 是 | `string` | minLength = 1 |
| review_id | 是 | `string` | minLength = 1 |
| model_ref | 否 | `(string \| null)` |  |
| reason | 否 | `(string \| null)` |  |
| usage | 否 | [Usage](#usage) |  |

## `HyperServiceExchange`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| sequence | 是 | `integer` | minimum = 1 |
| method | 是 | `"GET" \| "POST" \| "PUT" \| "PATCH"` |  |
| path_digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| request_digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| response_digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| status | 是 | `integer` | minimum = 200 · maximum = 599 |
| started_step | 是 | `integer` | minimum = 0 |
| settled_step | 是 | `integer` | minimum = 0 |

## `HyperServiceVersion`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| handoff_id | 是 | `string` |  |
| producer_task_id | 是 | `string` |  |
| publication_id | 是 | `string` |  |
| publication_version | 是 | `integer` | minimum = 1 |
| digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| path | 是 | `string` |  |
| receipt_id | 是 | `string` |  |
| upstream | 否 | [HyperSourceVersion](#hypersourceversion) 数组 |  |

## `HyperSettledWorkspace`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| status | 是 | `"completed" \| "incomplete" \| "not_applicable" \| "failed" \| "cancelled" \| "unavailable"` |  |
| blocker | 否 | `(string \| null)` | default = null |
| result | 否 | [HyperProgressReportPreview](#hyperprogressreportpreview) 或 `null` | default = null |

## `HyperSourceAssignment`

将用户输入的精确原文与本计划的责任归属绑定。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_revision | 是 | `integer` | minimum = 1 |
| quote | 是 | `string` | minLength = 1 |
| occurrence | 否 | `integer` 或 `null` |  |
| owner_index | 是 | `integer` 或 `null` |  |
| participant_indices | 是 | `Array<number>` |  |

## `HyperSourceVersion`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| handoff_id | 是 | `string` |  |
| producer_task_id | 是 | `string` |  |
| publication_id | 是 | `string` |  |
| publication_version | 是 | `integer` | minimum = 1 |
| digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| path | 是 | `string` |  |

## `HyperState`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| coordinator_id | 否 | `"hyperagent"` | default = "hyperagent" |
| database_epoch | 是 | `string` |  |
| dispatch_enabled | 是 | `boolean` |  |
| enabled | 否 | `boolean` | default = true |
| max_active_work_items | 否 | `integer` | default = 5 · minimum = 1 |
| config_revision | 是 | `integer` | minimum = 1 |
| coordinator_model_ref | 是 | `(string \| null)` |  |
| effective_model_ref | 是 | `(string \| null)` |  |
| model_source | 是 | `"explicit" \| "user_default"` |  |
| model_status | 是 | `"ready" \| "unconfigured" \| "unavailable"` |  |
| model_reason | 否 | `(string \| null)` |  |
| effective_from | 否 | `"next_accepted_coordination_job"` | default = "next_accepted_coordination_job" |
| startup_recovery | 否 | [StartupRecoveryProgress](#startuprecoveryprogress) 或 `null` | default = null |
| capacity | 否 | [HyperExecutionCapacity](#hyperexecutioncapacity) 或 `null` | GET 返回实时值，写操作重放可能返回历史快照。 |

## `HyperSynthesis`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| assessment_digest | 否 | `(string \| null)` | default = null |
| requirements | 是 | `Array<string>` |  |
| status | 是 | `"awaiting_evidence" \| "reviewing" \| "blocked" \| "verified"` |  |
| reason | 否 | `(string \| null)` | default = null |
| summary | 否 | `(string \| null)` | default = null |
| next_steps | 否 | `Array<string>` |  |
| citations | 否 | [SynthesisCitation](#synthesiscitation) 数组 |  |
| workspace_assessments | 否 | [HyperSettledWorkspace](#hypersettledworkspace) 数组 |  |

## `HyperTargetAnswer`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| text | 是 | `string` | minLength = 1 |

## `HyperTargetLookup`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| resolution_id | 是 | `string` | minLength = 1 |
| reference | 是 | `string` | minLength = 1 |

## `HyperTargetPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperTargetResolution](#hypertargetresolution) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperTargetResolution`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source_input_revision | 否 | `integer` 或 `null` | 将该接收方加入既有计划的后续原始输入。 |
| id | 是 | `string` |  |
| version | 是 | `integer` | minimum = 1 |
| objective_id | 是 | `string` |  |
| source_input_id | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| proposal_index | 是 | `integer` | minimum = 0 |
| outcome | 是 | `string` |  |
| workspace_reference | 是 | `(string \| null)` |  |
| state | 是 | `"needs_reference" \| "needs_choice" \| "registered"` |  |
| candidates | 是 | [HyperWorkspaceSummary](#hyperworkspacesummary) 数组 |  |
| workspace | 是 | [HyperWorkspaceSummary](#hyperworkspacesummary) 或 `null` |  |
| basis | 是 | `("id" \| "path" \| "alias" \| "user_choice" \| "native_task" \| "native_run" \| "existing_session" \| "binding" \| null)` |  |
| work_item_id | 是 | `(string \| null)` |  |
| answer_text | 是 | `(string \| null)` |  |
| existing_task_required | 否 | `boolean` | default = false |
| original_execution_ref | 否 | `(string \| null)` |  |
| instruction_received | 否 | `boolean` | default = false |
| adoption_run_id | 否 | `(string \| null)` |  |

## `HyperTaskAdoption`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| resolution_id | 是 | `string` | minLength = 1 |
| run_id | 是 | `string` | minLength = 1 |
| source_version | 是 | `string` | minLength = 1 |

## `HyperTaskControlReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| task_id | 是 | `string` |  |
| management_state | 是 | `"managed" \| "detached" \| "source_retired"` |  |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| control_epoch | 是 | `integer` | minimum = 1 |
| version | 是 | `integer` | minimum = 1 |

## `HyperTaskControlRequest`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| objective_id | 否 | `(string \| null)` |  |
| session_id | 否 | `(string \| null)` |  |
| run_id | 否 | `(string \| null)` |  |

## `HyperTaskDetail`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| created_at | 否 | `(string \| null)` |  |
| browser_report | 否 | [BrowserReportReference](#browserreportreference) 或 `null` |  |
| priority | 否 | `"normal" \| "urgent"` | default = "normal" |
| dependency_revision | 否 | `integer` 或 `null` |  |
| id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| outcome | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| state | 是 | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused"` |  |
| ready_since | 是 | `(string \| null)` |  |
| dependency_count | 是 | `integer` | minimum = 0 |
| version | 是 | `integer` | minimum = 1 |
| source_input_id | 是 | `string` |  |
| requirement_id | 是 | `string` |  |
| requested_settings | 是 | [HyperExecutionPreferences](#hyperexecutionpreferences) |  |
| session_id | 是 | `(string \| null)` |  |
| development_id | 是 | `(string \| null)` |  |
| closure | 是 | `string` |  |
| run_id | 否 | `(string \| null)` |  |
| dispatch_reason | 否 | `(string \| null)` |  |
| activity | 是 | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused" \| "queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "verifying_checkpoint" \| "checking_startup" \| "preparing_workspace" \| "waiting_capacity" \| "resume_waiting_capacity" \| "approved_waiting_capacity" \| "resume_queued" \| "run_paused" \| "stopping" \| "execution_finished" \| "execution_failed" \| "session_unavailable"` |  |
| execution | 否 | [HyperTaskExecution](#hypertaskexecution) 或 `null` | default = null |
| intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| objective_intent | 是 | `"active" \| "paused" \| "stopped"` |  |
| management_state | 是 | `"managed" \| "detached" \| "source_retired"` |  |
| control_epoch | 是 | `integer` | minimum = 1 |
| run_permission | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| settings_revision | 是 | `integer` | minimum = 1 |
| objective_control_epoch | 是 | `integer` | minimum = 1 |
| current_model_ref | 否 | `(string \| null)` |  |
| current_reasoning_effort | 否 | `(string \| null)` |  |
| settings_source | 否 | `"original_instruction" \| "work_item"` | default = "original_instruction" |
| model_change_status | 否 | `("pending" \| "held" \| null)` |  |
| permission_ceiling | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |

## `HyperTaskEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"hyper.task.changed"` |  |
| payload | 是 | [HyperTaskEventPayload](#hypertaskeventpayload) |  |

## `HyperTaskEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 否 | `string` | 工作区发布的结果可能影响目录搜索和近期活动时提供。<br>minLength = 1 |
| objective_id | 是 | `string` | minLength = 1 |
| task_id | 是 | `string` | minLength = 1 |
| source_version | 是 | `integer` | minimum = 1 |
| generation | 是 | `integer` | minimum = 1 |
| run_status | 是 | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |

## `HyperTaskExecution`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default = null |
| has_unknown_operations | 否 | `boolean` | default = false |
| generation | 是 | `integer` | minimum = 1 |
| run_status | 是 | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | default = null |
| reason | 否 | `(string \| null)` | default = null |
| development_status | 否 | `("open" \| "active" \| "waiting" \| "paused" \| "completed" \| "cancelled" \| "recovery_required" \| null)` | default = null |
| checkpoint_id | 否 | `(string \| null)` | default = null |
| verification_snapshot_id | 否 | `(string \| null)` | default = null |
| checks | 否 | [HyperCheckSummary](#hyperchecksummary) 数组 |  |
| delivery | 否 | [HyperDeliveryReference](#hyperdeliveryreference) 或 `null` | default = null |
| delivery_gap | 否 | `("missing_receipt" \| "unverified_answer" \| null)` | default = null |
| questions | 否 | [HyperPendingSubject](#hyperpendingsubject) 数组 |  |
| approvals | 否 | [HyperPendingSubject](#hyperpendingsubject) 数组 |  |

## `HyperTaskPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperTaskSummary](#hypertasksummary) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperTaskPriorityPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| objective_id | 是 | `string` | minLength = 1 |
| priority | 是 | `"normal" \| "urgent"` |  |

## `HyperTaskPriorityReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `string` |  |
| task_id | 是 | `string` |  |
| priority | 是 | `"normal" \| "urgent"` |  |
| version | 是 | `integer` | minimum = 1 |

## `HyperTaskSettingsPatch`

额外属性 `false` · 条件 allOf, anyOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| control_epoch | 是 | `integer` | minimum = 1 |
| objective_control_epoch | 是 | `integer` | minimum = 1 |
| expected_run_id | 否 | `(string \| null)` |  |
| model_ref | 否 | `(string \| null)` |  |
| reasoning_effort | 否 | `(string \| null)` |  |
| permission_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` |  |
| apply_mode | 否 | `"next_turn" \| "stop_then_restart"` | default = "next_turn" |

## `HyperTaskSettingsReceipt`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| task_id | 是 | `string` |  |
| task_title | 否 | `(string \| null)` |  |
| objective_id | 是 | `string` |  |
| settings_revision | 是 | `integer` | minimum = 1 |
| requested_settings | 是 | [HyperExecutionPreferences](#hyperexecutionpreferences) |  |
| model_effect | 是 | `"next_turn" \| "pending_restart" \| "unchanged"` |  |
| permission_effect | 是 | `"next_tool" \| "next_run" \| "unchanged"` |  |
| run_id | 否 | `(string \| null)` |  |

## `HyperTaskSummary`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| created_at | 否 | `(string \| null)` |  |
| priority | 否 | `"normal" \| "urgent"` | default = "normal" |
| id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| outcome | 是 | `string` |  |
| input_revision | 是 | `integer` | minimum = 1 |
| state | 是 | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused"` |  |
| ready_since | 是 | `(string \| null)` |  |
| dependency_count | 是 | `integer` | minimum = 0 |
| version | 是 | `integer` | minimum = 1 |
| activity | 是 | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused" \| "queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "verifying_checkpoint" \| "checking_startup" \| "preparing_workspace" \| "waiting_capacity" \| "resume_waiting_capacity" \| "approved_waiting_capacity" \| "resume_queued" \| "run_paused" \| "stopping" \| "execution_finished" \| "execution_failed" \| "session_unavailable"` |  |

## `HyperUnreadMessages`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| objective_id | 是 | `(string \| null)` |  |
| message_id | 是 | `string` |  |
| revision | 是 | `integer` | minimum = 1 |
| changed_at | 是 | `string` | format = "date-time" |
| token | 是 | `string` |  |

## `HyperWorkspaceActivity`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"report" \| "delivery"` |  |
| version | 是 | `integer` | minimum = 1 |
| digest | 是 | `string` |  |
| task_id | 是 | `string` |  |
| objective_id | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |
| occurred_at | 是 | `string` | format = "date-time" |
| summary | 是 | `string` |  |

## `HyperWorkspaceActivityPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperWorkspaceActivity](#hyperworkspaceactivity) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperWorkspaceActivityRef`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` |  |
| kind | 是 | `"report" \| "delivery"` |  |
| version | 是 | `integer` | minimum = 1 |
| digest | 是 | `string` |  |
| task_id | 是 | `string` |  |

## `HyperWorkspaceEvidence`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| joint | 否 | [HyperJointAttempt](#hyperjointattempt) 或 `null` | default = null |
| session_id | 是 | `string` |  |
| task_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |
| snapshot_id | 是 | `string` |  |
| snapshot_digest | 是 | `string` |  |
| message_id | 是 | `string` |  |
| message_version | 是 | `integer` | minimum = 1 |
| message_digest | 是 | `string` |  |
| check | 是 | `string` |  |
| summary_digest | 否 | `(string \| null)` | default = null |
| process_ids | 是 | `Array<string>` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |

## `HyperWorkspacePage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperWorkspaceSummary](#hyperworkspacesummary) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperWorkspacePolicy`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| intake | 是 | `"inherit" \| "paused"` |  |
| workspace_id | 是 | `string` |  |
| version | 是 | `integer` | minimum = 1 |

## `HyperWorkspacePolicyPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 · maxLength = 256 |
| intake | 是 | `"inherit" \| "paused"` |  |

## `HyperWorkspaceProfileReview`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checked_state | 否 | `("unverified" \| "verified" \| "stale" \| "review_needed" \| "conflicting" \| null)` |  |
| workspace_id | 是 | `string` |  |
| version | 是 | `integer` | minimum = 1 |
| database_epoch | 是 | `string` |  |
| description | 是 | `string` |  |
| state | 是 | `"unverified" \| "verified" \| "stale" \| "review_needed" \| "conflicting"` |  |
| verified_source | 否 | [HyperPurposeEvidence](#hyperpurposeevidence) 或 `null` |  |
| checked_at | 否 | `(string \| null)` |  |
| suggestions | 是 | [HyperPurposeSuggestion](#hyperpurposesuggestion) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperWorkspaceRegistration`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 |
| source_input_id | 是 | [Id](#id) |  |
| root_path | 是 | `string` | minLength = 1 · maxLength = 32767 |
| base_path | 否 | `(string \| null)` |  |
| create_directory | 否 | `boolean` | default = false |

## `HyperWorkspaceRegistrationState`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| root_path | 是 | `string` | minLength = 1 |
| status | 是 | `"queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "succeeded"` |  |
| job_id | 否 | [Id](#id) 或 `null` |  |
| outcome | 否 | `("registered" \| "created" \| "reused" \| null)` |  |
| workspace_id | 否 | [Id](#id) 或 `null` |  |
| reason | 否 | `(string \| null)` |  |
| message | 否 | `(string \| null)` |  |

## `HyperWorkspaceReport`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_purpose | 否 | `(string \| null)` |  |
| id | 是 | `string` |  |
| kind | 是 | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | 是 | `integer` | minimum = 1 |
| digest | 是 | `string` |  |
| workspace_id | 是 | `string` |  |
| workspace_name | 是 | `string` |  |
| task_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| run_id | 是 | `string` |  |
| generation | 是 | `integer` | minimum = 1 |
| summary | 是 | `string` |  |
| created_at | 是 | `string` | format = "date-time" |
| review_id | 否 | `(string \| null)` |  |

## `HyperWorkspaceReportPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [HyperWorkspaceReport](#hyperworkspacereport) 数组 |  |
| next_cursor | 否 | `(string \| null)` |  |

## `HyperWorkspaceSummary`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| recent_match | 否 | [HyperWorkspaceActivityRef](#hyperworkspaceactivityref) 或 `null` |  |
| description | 否 | `string` | default = "" |
| aliases | 否 | `Array<string>` |  |
| binding_revision | 否 | `integer` 或 `null` |  |
| location_epoch | 否 | `integer` | default = 1 · minimum = 1 |
| id | 是 | `string` |  |
| version | 是 | `integer` | minimum = 1 |
| name | 是 | `string` |  |
| root_path | 是 | `string` |  |

</details>

<a id="group-i"></a>

<details>
<summary>I · 19</summary>

## `Id`

不透明标识，客户端不能据此推导文件路径。

类型 `string`

## `ImportPlanCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source_ref | 是 | [SourceReference](#sourcereference) |  |
| write_scope | 是 | [WriteScope](#writescope) |  |
| conflict_policy | 否 | `"reject" \| "rename"` | default = "reject" |

## `IndexRebuild`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| index_name | 是 | `"memory_keyword" \| "memory_semantic"` |  |
| scope | 否 | `"user" \| "workspace"` | default = "user" |
| workspace_id | 否 | `(string \| null)` | default = null |

## `IndexRebuildCancel`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `integer` | minimum = 1 |

## `IndexRebuildJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"index_rebuild"` | default = "index_rebuild" |
| index_name | 是 | `"memory_keyword" \| "memory_semantic"` |  |
| items_indexed | 是 | `integer` | minimum = 0 |
| items_skipped | 否 | `integer` | default = 0 · minimum = 0 |
| scope | 否 | `"user" \| "workspace"` | default = "user" |
| workspace_id | 否 | `(string \| null)` | default = null |
| usage | 否 | [Usage](#usage) |  |
| diagnostics | 否 | [Diagnostic](#diagnostic) 数组 |  |

## `InputBlock`

类型 [InputTextBlock](#inputtextblock) 或 [InputImageBlock](#inputimageblock)

## `InputImageBlock`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"image"` |  |
| artifact_id | 是 | [Id](#id) |  |
| detail | 否 | `"auto" \| "low" \| "high"` | default = "auto" |

## `InputProgressEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"input.accepted" \| "input.applied"` |  |
| payload | 是 | [InputProgressEventPayload](#inputprogresseventpayload) |  |

## `InputProgressEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| input_id | 是 | [Id](#id) |  |
| status | 是 | `"pending" \| "applied" \| "rejected" \| "superseded"` |  |
| applied_generation | 是 | `integer` 或 `null` |  |

## `InputRequestEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"input.request"` |  |
| payload | 是 | [InputRequestEventPayload](#inputrequesteventpayload) |  |

## `InputRequestEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| question_id | 是 | [Id](#id) |  |
| prompt | 是 | `string` |  |
| input_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| reason | 是 | `string` |  |

## `InputTextBlock`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"text"` |  |
| text | 是 | `string` | minLength = 1 |

## `InstallationExecute`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| plan_digest | 是 | [Digest](#digest) |  |
| expected_version | 是 | `integer` | minimum = 1 |

## `InstallationJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"installation"` |  |
| resource_kind | 是 | `"skill" \| "plugin"` |  |
| installed_resource_id | 是 | [Id](#id) |  |
| environment_id | 是 | [Id](#id) 或 `null` |  |

## `InstallationPlan`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| kind | 是 | `"skill" \| "plugin"` |  |
| source_ref | 是 | [SourceReference](#sourcereference) |  |
| digest | 是 | [Digest](#digest) |  |
| write_scope | 是 | [WriteScope](#writescope) |  |
| components | 是 | [ResourceSource](#resourcesource) 数组 |  |
| dependencies | 是 | `Array<string>` |  |
| permissions | 是 | `Array<string>` |  |
| approval_ids | 是 | [Id](#id) 数组 |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |
| expires_at | 是 | `string` | format = "date-time" |
| status | 是 | `"ready" \| "awaiting_approval" \| "approved" \| "executing" \| "completed" \| "failed" \| "expired"` |  |
| job_id | 否 | [Id](#id) 或 `null` |  |
| archive_artifact_id | 否 | [Id](#id) 或 `null` |  |

## `InstallationSettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| max_files | 否 | `integer` | default = 10000 · minimum = 1 |
| max_file_bytes | 否 | `integer` | default = 8388608 · minimum = 1 |
| max_package_bytes | 否 | `integer` | default = 67108864 · minimum = 1 |
| max_archive_bytes | 否 | `integer` | default = 67108864 · minimum = 1 |
| source_timeout_seconds | 否 | `integer` | default = 120 · minimum = 1 |
| install_timeout_seconds | 否 | `integer` | default = 600 · minimum = 1 |
| plan_ttl_seconds | 否 | `integer` | default = 1800 · minimum = 1 |

## `IntentDecision`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| acceptance_outcomes | 否 | [UserOutcome](#useroutcome) 数组 | 实施前选定的用户可见验收结果。旧版决定可能省略。<br>maxItems = 16 |
| intent | 是 | `"code_change" \| "question" \| "debug" \| "research"` |  |
| complexity | 是 | `"simple" \| "moderate" \| "complex"` |  |
| estimated_files | 是 | `integer` | minimum = 0 · maximum = 100000 |
| needs_verification | 是 | `boolean` | 执行后是否还需验收。只读检查、解释或取证本身可以是主要工作，仅委派这些工作不会自动要求二次复核。 |
| independent_verification | 否 | `boolean` | 用户或项目是否明确要求在主要工作之后独立验收。委派主要只读分析本身不构成此要求。<br>default = false |
| verification_risks | 否 | `Array<"permissions" \| "credentials" \| "isolation" \| "data_integrity" \| "recovery" \| "destructive_effects">` | 需要加强核验的敏感行为变更。<br>default = [] |
| reason | 是 | `string` | minLength = 1 · maxLength = 2048 |

## `Invocation`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength = 1 |
| version | 否 | `integer` | default = 1 · minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| run_id | 是 | `string` | minLength = 1 |
| parent_id | 否 | `(string \| null)` | default = null |
| kind | 是 | `"main_agent" \| "subagent" \| "command_check" \| "workflow"` |  |
| agent_ref | 否 | `(string \| null)` | default = null |
| task_id | 否 | `(string \| null)` | default = null |
| title | 否 | `(string \| null)` | default = null |
| depth | 否 | `integer` | default = 0 · minimum = 0 |
| generation | 是 | `integer` | minimum = 1 |
| status | 否 | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` | default = "running" |
| model_ref | 否 | `(string \| null)` | default = null |
| summary | 否 | `(string \| null)` | default = null |
| structured_result | 否 | 映射值 [JsonValue](#jsonvalue) 或 `null` | default = null |
| artifact_ids | 否 | `Array<string>` |  |
| usage | 否 | [Usage](#usage) |  |
| debug_capabilities | 否 | `Array<"events" \| "context" \| "state" \| "node_breakpoints">` |  |
| input_snapshot_id | 否 | `(string \| null)` | default = null |
| output_snapshot_id | 否 | `(string \| null)` | default = null |
| output_integrated | 否 | `boolean` | default = false |
| phases | 否 | [PhaseSummary](#phasesummary) 数组 |  |

## `InvocationPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Invocation](#invocation) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

</details>

<a id="group-j"></a>

<details>
<summary>J · 11</summary>

## `Job`

额外属性 `true` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| kind | 是 | `"workspace_import" \| "workspace_registration" \| "workspace_export" \| "fork" \| "export" \| "share" \| "installation" \| "git" \| "memory_extraction" \| "mcp_connection" \| "index_rebuild" \| "provider_test" \| "model_discovery" \| "workflow_conversion" \| "working_copy" \| "changeset" \| "approval_continuation" \| "hyper_coordination" \| "hyper_conversation" \| "hyper_review" \| "hyper_experience" \| "session_title" \| "session_delete"` |  |
| status | 是 | [JobStatus](#jobstatus) |  |
| run_id | 否 | [Id](#id) 或 `null` |  |
| attempts | 是 | `integer` | minimum = 0 |
| result | 是 | [JobResult](#jobresult) 或 `null` |  |
| artifact_ids | 是 | [Id](#id) 数组 |  |
| approval_ids | 是 | [Id](#id) 数组 |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `JobAccepted`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| job_id | 是 | [Id](#id) |  |
| status | 是 | `"queued" \| "running" \| "waiting_approval"` |  |
| operation_id | 否 | [Id](#id) 或 `null` |  |
| links | 是 | `{ [key: string]: string }` |  |

## `JobEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"job.status"` |  |
| payload | 是 | [JobEventPayload](#jobeventpayload) |  |

## `JobEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| job_id | 是 | [Id](#id) |  |
| kind | 否 | `string` | 记录版本对应的作业类型。旧事件可能省略。<br>minLength = 1 |
| attempts | 否 | `integer` | minimum = 0 |
| updated_at | 否 | `string` | format = "date-time" |
| working_copy_id | 否 | [Id](#id) |  |
| version | 是 | `integer` | minimum = 1 |
| status | 是 | [JobStatus](#jobstatus) |  |
| result_url | 否 | `(string \| null)` |  |

## `JobPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Job](#job) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `JobResult`

类型 [ApprovalContinuationJobResult](#approvalcontinuationjobresult) 或 [HyperCoordinationJobResult](#hypercoordinationjobresult) 或 [HyperConversationJobResult](#hyperconversationjobresult) 或 [HyperReviewJobResult](#hyperreviewjobresult) 或 [HyperExperienceJobResult](#hyperexperiencejobresult) 或 [SessionTitleJobResult](#sessiontitlejobresult) 或 [McpConnectionJobResult](#mcpconnectionjobresult) 或 [WorkspaceImportJobResult](#workspaceimportjobresult) 或 [WorkspaceRegistrationJobResult](#workspaceregistrationjobresult) 或 [WorkspaceExportJobResult](#workspaceexportjobresult) 或 [ForkJobResult](#forkjobresult) 或 [ExportJobResult](#exportjobresult) 或 [ShareJobResult](#sharejobresult) 或 [InstallationJobResult](#installationjobresult) 或 [GitJobResult](#gitjobresult) 或 [MemoryExtractionJobResult](#memoryextractionjobresult) 或 [IndexRebuildJobResult](#indexrebuildjobresult) 或 [ProviderTestJobResult](#providertestjobresult) 或 [ModelDiscoveryJobResult](#modeldiscoveryjobresult) 或 [WorkflowConversionJobResult](#workflowconversionjobresult) 或 [WorkingCopyJobResult](#workingcopyjobresult) 或 [ChangeSetJobResult](#changesetjobresult) 或 [SessionDeleteJobResult](#sessiondeletejobresult)

## `JobResume`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `integer` | minimum = 1 |

## `JobStatus`

类型 `"queued" \| "running" \| "cancelling" \| "waiting_approval" \| "succeeded" \| "failed" \| "cancelled" \| "recovery_required"`

## `JsonObject`

应用定义的 JSON 对象，仍受外层请求结构约束。

类型 映射值 [JsonValue](#jsonvalue)

## `JsonSchemaDocument`

受限的 JSON Schema 2020-12，仅允许本地 $ref。服务校验可用词汇。

类型 映射值 [JsonValue](#jsonvalue)

## `JsonValue`

应用定义的有限 JSON 值。未知工具字段只允许出现在显式动态值中。

类型 `unknown`

</details>

<a id="group-k"></a>

<details>
<summary>K · 2</summary>

## `KalibrOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| goal | 是 | `string` | minLength = 1 |
| tenant_id | 是 | `string` | minLength = 1 |
| paths | 是 | `{ [key: string]: string }` |  |

## `KeyringCredentialCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `"system_keyring"` |  |
| kind | 是 | [CredentialKind](#credentialkind) |  |
| write_scope | 是 | [WriteScope](#writescope) |  |
| label | 否 | `string` |  |
| secret | 是 | `(string \| Schemas["OAuthTokenValue"])` | writeOnly = true |

</details>

<a id="group-l"></a>

<details>
<summary>L · 2</summary>

## `Limits`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| concurrent_runs | 否 | `integer` | 每个服务进程的并发运行槽数，超出部分保留在持久队列。<br>default = 5 · minimum = 1 |
| subagents_per_run | 否 | `integer` | default = 5 · minimum = 1 |
| concurrent_model_requests | 否 | `integer` | default = 10 · minimum = 1 |
| tool_timeout_seconds | 否 | `integer` | default = 120 · minimum = 1 |
| event_retention_days | 否 | `integer` | default = 7 · minimum = 1 |
| checkpoints_per_thread | 否 | `integer` | default = 100 · minimum = 1 |
| database_backups | 否 | `integer` | default = 5 · minimum = 1 |

## `Loop`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | [Id](#id) |  |
| counter | 是 | `string` | minLength = 1 |
| entry | 是 | `string` | minLength = 1 |
| back_edge | 是 | [Edge](#edge) |  |
| initial | 否 | `0` | default = 0 |
| max_iterations | 是 | `integer` | minimum = 1 |
| on_exhausted | 否 | `"pause"` | default = "pause" |

</details>

<a id="group-m"></a>

<details>
<summary>M · 51</summary>

## `McpAuthConfig`

类型 `({ "type": "none" } \| { "type": "bearer"; "credential_ref": Schemas["Id"] } \| { "type": "oauth2"; "credential_ref"?: (Schemas["Id"] \| null); "scopes"?: Array<string>; "client_id"?: string; "authorization_url"?: string; "token_url"?: string; "pkce"?: true })`

## `McpConnection`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| server_id | 是 | [Id](#id) |  |
| session_id | 是 | [Id](#id) |  |
| execution_context | 是 | [ExecutionContext](#executioncontext) |  |
| status | 是 | `"disconnected" \| "connecting" \| "ready" \| "idle" \| "failed" \| "closing"` |  |
| protocol_version | 否 | `(string \| null)` |  |
| job_id | 否 | [Id](#id) 或 `null` | 持久启动作业，包含连接审批和结果核对。 |
| last_error | 否 | [Diagnostic](#diagnostic) 或 `null` |  |

## `McpConnectionConfig`

类型 [StdioConnectionConfig](#stdioconnectionconfig) 或 [HttpConnectionConfig](#httpconnectionconfig)

## `McpConnectionCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | [Id](#id) |  |
| execution_context | 是 | [ExecutionContext](#executioncontext) |  |

## `McpConnectionJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"mcp_connection"` |  |
| connection_id | 是 | [Id](#id) |  |
| status | 是 | `"ready" \| "disconnected"` | 已核对的历史启动可在断开状态结束，无需重复启动。 |

## `McpConnectionPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [McpConnection](#mcpconnection) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `McpServer`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| name | 是 | `string` |  |
| description | 否 | `string` |  |
| connection | 是 | [McpConnectionConfig](#mcpconnectionconfig) |  |
| source | 是 | [ResourceSource](#resourcesource) |  |
| enabled | 是 | `boolean` |  |
| authorization_status | 是 | `"not_required" \| "required" \| "pending" \| "authorized" \| "failed"` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `McpServerCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength = 1 |
| description | 否 | `string` |  |
| connection | 是 | [McpConnectionConfig](#mcpconnectionconfig) |  |
| write_scope | 是 | [WriteScope](#writescope) |  |
| enabled | 否 | `boolean` | default = false |

## `McpServerPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [McpServer](#mcpserver) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `McpServerPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 否 | `string` | minLength = 1 |
| description | 否 | `string` |  |
| connection | 否 | [McpConnectionConfig](#mcpconnectionconfig) |  |
| enabled | 否 | `boolean` |  |

## `McpStatusEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"mcp.status"` |  |
| payload | 是 | [McpStatusEventPayload](#mcpstatuseventpayload) |  |

## `McpStatusEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| server_id | 是 | [Id](#id) |  |
| authorization_id | 否 | [Id](#id) |  |
| tool_id | 否 | [Id](#id) |  |
| connection_id | 否 | [Id](#id) 或 `null` |  |
| version | 是 | `integer` | minimum = 1 |
| status | 是 | `string` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `McpTool`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| server_id | 是 | [Id](#id) |  |
| name | 是 | `string` |  |
| qualified_name | 是 | `string` |  |
| description | 否 | `string` |  |
| input_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | 否 | [JsonSchemaDocument](#jsonschemadocument) 或 `null` |  |
| enabled | 是 | `boolean` |  |
| catalog_digest | 是 | [Digest](#digest) |  |
| catalog_approved | 是 | `boolean` |  |
| annotations | 否 | [JsonObject](#jsonobject) |  |

## `McpToolNode`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"mcp_tool"` |  |
| input_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | 是 | 映射值 [Binding](#binding) |  |
| permission | 否 | [Permission](#permission) |  |
| timeout_seconds | 否 | `integer` | minimum = 1 |
| on_error | 否 | [ErrorPolicy](#errorpolicy) |  |
| state_writes | 否 | [JsonObject](#jsonobject) |  |
| server_ref | 是 | `string` | minLength = 1 |
| tool_name | 是 | `string` | minLength = 1 |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |

## `McpToolPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [McpTool](#mcptool) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `McpToolPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 是 | `boolean` |  |
| catalog_digest | 是 | [Digest](#digest) |  |

## `Memory`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| scope | 是 | `"user" \| "workspace"` |  |
| scope_id | 是 | [Id](#id) |  |
| content | 是 | `string` |  |
| category | 是 | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| confidence | 是 | `number` | minimum = 0 · maximum = 1 |
| source_ids | 是 | [Id](#id) 数组 |  |
| source_digest | 否 | [Digest](#digest) 或 `null` |  |
| never_forget | 是 | `boolean` |  |
| status | 是 | `"active" \| "superseded" \| "expired"` |  |
| supersedes | 否 | [Id](#id) 或 `null` |  |

## `MemoryCreate`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scope | 否 | `"user" \| "workspace"` |  |
| workspace_id | 否 | [Id](#id) 或 `null` |  |
| session_id | 否 | [Id](#id) 或 `null` |  |
| content | 是 | `string` | minLength = 1 |
| category | 是 | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| never_forget | 否 | `boolean` | default = false |

## `MemoryEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) 或 `null` |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` 或 `null` |  |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"memory.changed"` |  |
| payload | 是 | [MemoryEventPayload](#memoryeventpayload) |  |

## `MemoryEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| memory_id | 是 | [Id](#id) |  |
| version | 是 | `integer` | minimum = 1 |
| action | 是 | `"created" \| "updated" \| "deleted"` |  |
| namespace | 否 | `"coordination"` |  |

## `MemoryExtractionJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"memory_extraction"` |  |
| memory_ids | 是 | [Id](#id) 数组 |  |
| source_digest | 是 | [Digest](#digest) |  |
| usage | 否 | [Usage](#usage) |  |
| diagnostics | 否 | [Diagnostic](#diagnostic) 数组 |  |

## `MemoryPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Memory](#memory) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `MemoryPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| content | 否 | `string` | minLength = 1 |
| category | 否 | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| never_forget | 否 | `boolean` |  |
| status | 否 | `"active" \| "superseded" \| "expired"` |  |

## `MemorySearch`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| query | 是 | `string` | minLength = 1 |
| scope | 是 | `"user" \| "workspace"` |  |
| workspace_id | 否 | [Id](#id) 或 `null` |  |
| mode | 否 | `"auto" \| "keyword" \| "semantic"` | default = "auto" |
| limit | 否 | `integer` | default = 5 · minimum = 1 · maximum = 100 |

## `MemorySearchResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| mode | 是 | `"keyword" \| "semantic"` |  |
| items | 是 | `Array<{ "memory": Schemas["Memory"]; "score": (number \| null); [key: string]: unknown }>` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |
| usage | 否 | [Usage](#usage) |  |

## `MemorySettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| automatic_extraction | 否 | `boolean` | default = false |
| extraction_model_ref | 否 | `(string \| null)` |  |
| top_k | 否 | `integer` | default = 5 · minimum = 1 |
| retrieval_enabled | 否 | `boolean` | default = true |
| embedding_provider_ref | 否 | `(string \| null)` | 服务级引用，指向启用且声明了嵌入模型的用户级服务商。<br>default = null |

## `Message`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| session_id | 是 | [Id](#id) |  |
| turn_id | 否 | [Id](#id) 或 `null` |  |
| invocation_id | 否 | [Id](#id) 或 `null` |  |
| attempt_id | 否 | [Id](#id) 或 `null` |  |
| role | 是 | `"user" \| "assistant" \| "tool" \| "system" \| "coordinator"` |  |
| agent_name | 否 | `(string \| null)` |  |
| content_blocks | 是 | [ContentBlock](#contentblock) 数组 |  |
| status | 是 | `"streaming" \| "completed" \| "failed" \| "superseded"` |  |
| source_ids | 否 | [Id](#id) 数组 |  |
| content_digest | 是 | [Digest](#digest) |  |

## `MessageCompletedEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"message.completed"` |  |
| payload | 是 | [MessageCompletedEventPayload](#messagecompletedeventpayload) |  |

## `MessageCompletedEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | [Id](#id) |  |
| block_id | 否 | [Id](#id) |  |
| content_digest | 是 | [Digest](#digest) |  |
| message_url | 是 | `string` | format = "uri-reference" |

## `MessageDeltaEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"message.delta" \| "reasoning.delta"` |  |
| payload | 是 | [MessageDeltaEventPayload](#messagedeltaeventpayload) |  |

## `MessageDeltaEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | [Id](#id) |  |
| block_id | 是 | [Id](#id) |  |
| delta_index | 是 | `integer` | minimum = 0 |
| text | 是 | `string` |  |

## `MessageFailedEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"message.failed"` |  |
| payload | 是 | [MessageFailedEventPayload](#messagefailedeventpayload) |  |

## `MessageFailedEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 是 | [Id](#id) |  |
| error | 是 | [Diagnostic](#diagnostic) |  |
| effective_attempt_id | 否 | [Id](#id) 或 `null` |  |

## `MessageHit`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message | 是 | [Message](#message) |  |
| snippet | 是 | `string` |  |
| score | 否 | `(number \| null)` |  |

## `MessageHitPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [MessageHit](#messagehit) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `MessagePage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Message](#message) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `ModelActivity`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| state | 是 | `"waiting" \| "receiving" \| "retrying"` |  |
| invocation_id | 是 | `string` |  |
| attempt_id | 否 | `(string \| null)` | default = null |
| retry_attempt | 否 | `integer` | default = 0 · minimum = 0 |
| max_retries | 否 | `integer` | default = 0 · minimum = 0 |
| reason | 否 | `("timeout" \| "connection" \| "service_unavailable" \| "rate_limited" \| "transient_error" \| null)` | default = null |

## `ModelDiscover`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|

## `ModelDiscoveryJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"model_discovery"` |  |
| provider_id | 是 | [Id](#id) |  |
| models | 是 | [DiscoveredModel](#discoveredmodel) 数组 |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `ModelMetadataSource`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"provider" \| "sdk"` |  |
| label | 是 | `string` | minLength = 1 |
| version | 否 | `(string \| null)` | default = null |
| fields | 是 | `Array<string>` |  |

## `ModelOutputPerformance`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| duration_ms | 是 | `number` | minimum = 0 |
| first_output_ms | 否 | `(number \| null)` | default = null |
| first_text_ms | 否 | `(number \| null)` | default = null |
| output_tokens | 否 | `integer` 或 `null` | default = null |
| observed_output_tokens | 否 | `integer` | default = 0 · minimum = 0 |
| source | 是 | `"provider" \| "local_estimate" \| "unavailable"` |  |

## `ModelPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | `Array<(Schemas["ModelProfile"] \| Schemas["DiscoveredModel"])>` |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `ModelProfile`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength = 1 |
| context_window_tokens | 是 | `integer` | 声明的上下文容量。context_window_kind 区分输入输出共享或独立输入。<br>minimum = 1 |
| context_window_kind | 否 | `"shared" \| "input"` | 能力未知时按保守的共享窗口处理。<br>default = "shared" |
| max_output_tokens | 是 | `integer` | 模型单次请求支持的最大输出 Token。<br>minimum = 1 |
| vision | 是 | `boolean` | 用户声明的图片输入能力，覆盖集成的静态元数据。 |
| tool_calling | 是 | `boolean` |  |
| structured_output | 是 | `boolean` |  |
| reasoning | 否 | `boolean` | 用户声明的推理能力，启用思考强度设置前必须声明。<br>default = false |
| reasoning_effort | 否 | `(string \| null)` | 为模型指定的思考强度，省略时沿用服务商默认值。<br>default = null |
| reasoning_effort_levels | 否 | `Array<string>` | 用户声明的强度等级，空列表表示未知。<br>default = [] · uniqueItems = true |
| image_media_types | 否 | `Array<string>` |  |
| capability_source | 否 | `"declared" \| "discovered" \| "tested"` |  |

## `ModuleCheckRecord`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scope_id | 是 | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| fingerprint | 是 | `string` | minLength = 1 · maxLength = 512 |
| snapshot | 是 | `{ [key: string]: unknown }` |  |
| module_versions | 是 | `{ [key: string]: unknown }` |  |
| status | 否 | `"queued" \| "passed" \| "failed" \| "blocked" \| "stale"` | default = "queued" |
| task_id | 否 | `(string \| null)` |  |
| observed_task_revision | 否 | `integer` | default = 0 · minimum = 0 |
| run_id | 是 | `string` | minLength = 1 · maxLength = 512 |
| report | 否 | [VerificationReport](#verificationreport) 或 `null` |  |
| receipts | 否 | `Array<{ [key: string]: unknown }>` | maxItems = 256 |
| attempts | 否 | `integer` | default = 0 · minimum = 0 |
| recovery_context_digest | 否 | `(string \| null)` |  |
| retained_process_ids | 否 | `Array<string>` | maxItems = 256 |
| policy_blocked | 否 | `boolean` | default = false |

## `ModuleDelivery`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| module_id | 是 | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| version | 是 | `integer` | minimum = 1 |
| snapshot | 是 | `{ [key: string]: unknown }` |  |
| dependency_versions | 否 | `{ [key: string]: unknown }` |  |
| status | 否 | `"delivered" \| "accepted" \| "stale"` | default = "delivered" |
| summary | 是 | `string` | minLength = 1 · maxLength = 32768 |
| publication_key | 是 | `string` | minLength = 1 · maxLength = 512 |
| owner_epoch | 否 | `integer` 或 `null` |  |

## `ModulePipelinePlan`

批准计划只确定拟议归属，不能授予文件权限。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| design_summary | 是 | `string` | minLength = 1 · maxLength = 4096 |
| requirements | 是 | `{ [key: string]: unknown }` | 稳定的需求标识对应可观测的验收条件。通过启用的必需检查中的 scopes.requirement_ids 显式绑定。 |
| modules | 是 | [ModulePlan](#moduleplan) 数组 | minItems = 1 · maxItems = 64 |
| relationships | 否 | [ModuleRelationship](#modulerelationship) 数组 | 运行期调用、数据与共享状态约定。与开发顺序分开，通过必需的组合或整体检查中的 scopes.relationship_ids 绑定。<br>maxItems = 128 |
| scopes | 否 | [ModuleVerificationScope](#moduleverificationscope) 数组 | 按实际变更声明检查。允许增量覆盖，缺少模块、要求或关系覆盖会阻止最终验收。一个必需检查可覆盖多个模块。关系检查必须同时包含两个端点。<br>maxItems = 128 |
| non_goals | 否 | `Array<string>` | maxItems = 64 |

## `ModulePipelineState`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| plan | 是 | [ModulePipelinePlan](#modulepipelineplan) |  |
| revision | 否 | `integer` | default = 1 · minimum = 1 |
| baseline_snapshot | 是 | `{ [key: string]: unknown }` |  |
| owners | 否 | `{ [key: string]: unknown }` |  |
| deliveries | 否 | `{ [key: string]: unknown }` |  |
| publication_receipts | 否 | 映射值 [ModuleDelivery](#moduledelivery) |  |
| checks | 否 | `{ [key: string]: unknown }` |  |
| repair_limit | 否 | `integer` 或 `null` | default = 3 |
| repair_batches | 否 | [ModuleRepairBatch](#modulerepairbatch) 数组 |  |
| repair_requests | 否 | `{ [key: string]: string }` |  |

## `ModulePlan`

交付单元。owner_key 单独绑定持久任务。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 由范围和 depends_on 引用的稳定交付单元 ID。<br>pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| owner_key | 是 | `string` | 固定的原始文件负责人。主智能体使用 main，开发者通过同名 start_agent_task.owner_key 绑定。修订与补修不能转移文件归属。<br>pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| objective | 是 | `string` | minLength = 1 · maxLength = 4096 |
| files | 是 | `Array<string>` | 本模块负责的精确工作区相对文件，含新增测试。使用正斜杠，不允许点号、目录、通配符、绝对路径或 .git。不同所有者不能重叠。声明不授予文件权限。<br>minItems = 1 · maxItems = 256 |
| acceptance_criteria | 是 | `Array<string>` | minItems = 1 · maxItems = 64 |
| depends_on | 否 | `Array<string>` | 本模块启动前确需已验收产物的前置模块 ID。依赖必须无环。运行时调用或共享稳定接口本身不构成串行要求。<br>maxItems = 64 |
| dependency_notes | 否 | `string` | depends_on 非空时须说明前置产物和放行条件。<br>default = "" · maxLength = 4096 |
| interface_contract | 否 | `string` | 独立开发需要的共享输入、输出和调用或数据约定。<br>default = "" · maxLength = 4096 |
| parallel_notes | 是 | `string` | 说明哪些工作可以并行、哪些必须等待，避免无依据拆分。<br>minLength = 1 · maxLength = 4096 |

## `ModuleRelationship`

运行时交互与开发顺序分开，交互可以成环。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| source | 是 | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| target | 是 | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| kind | 是 | `"call" \| "data" \| "shared_state"` |  |
| contract | 是 | `string` | minLength = 1 · maxLength = 4096 |

## `ModuleRepairBatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength = 1 · maxLength = 512 |
| module_ids | 是 | `Array<string>` | minItems = 1 · maxItems = 64 |
| scope_ids | 是 | `Array<string>` | minItems = 1 · maxItems = 128 |
| feedback | 是 | `string` | minLength = 1 · maxLength = 32768 |
| dispatched | 否 | `Array<string>` | maxItems = 64 |
| fingerprint | 是 | `string` | minLength = 1 · maxLength = 512 |
| issue_fingerprint | 否 | `(string \| null)` |  |
| check_fingerprints | 否 | `{ [key: string]: unknown }` |  |
| remaining_criteria | 否 | `(Array<string> \| null)` | default = null |
| strategy_adjustment | 否 | `boolean` | default = false |

## `ModuleVerificationScope`

固定模块组合的一项检查，不能自行证明输入范围完整。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| level | 是 | `"module" \| "group" \| "overall"` |  |
| module_ids | 是 | `Array<string>` | 模块检查指定一个模块，组合检查至少两个，必需的整体检查包含全部模块。自动包含模块文件及必要的已验收输入。<br>minItems = 1 · maxItems = 64 |
| requirement_ids | 否 | `Array<string>` | 本检查核验的 plan.requirements 键。每项要求至少绑定一个启用的必需检查，单有指令不足以证明覆盖。<br>maxItems = 64 |
| relationship_ids | 否 | `Array<string>` | 一同检查的 plan.relationships 标识。每条关系都需要包含两个端点模块且已启用的必需组合或整体检查。<br>maxItems = 64 |
| input_paths | 否 | `Array<string>` | 检查额外需要的精确工作区相对文件。模块文件已由 module_ids 包含，无需额外文件时省略或使用空数组。用正斜杠，不接受点号、目录或通配符。其他模块的文件须先交付，未指定所有者的文件须在许可视图内。声明不增加权限。<br>maxItems = 1024 |
| check | 是 | [VerificationCheck](#verificationcheck) |  |

</details>

<a id="group-n"></a>

<details>
<summary>N · 1</summary>

## `NetworkTarget`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| host | 是 | `string` | 精确 DNS 主机名或 IP 地址。拒绝 URL 和通配符，审查前规范化主机名。<br>minLength = 1 · maxLength = 253 |
| port | 是 | `integer` | minimum = 1 · maximum = 65535 |
| allow_private | 否 | `boolean` | 显式允许该目标使用私有或回环地址。隔离命令仍须一次性高风险审查。<br>default = false |

</details>

<a id="group-o"></a>

<details>
<summary>O · 8</summary>

## `OAuthCallbackResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| authorization_id | 是 | [Id](#id) |  |
| status | 是 | `"authorized" \| "denied" \| "failed"` |  |
| message | 是 | `string` |  |

## `OAuthTokenValue`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| access_token | 是 | `string` | minLength = 1 · writeOnly = true |
| refresh_token | 否 | `string` | minLength = 1 · writeOnly = true |
| expires_at | 否 | `string` | 必须包含明确时区。未知时省略，不接受 null 或数字时间戳。<br>format = "date-time" |
| scopes | 否 | `Array<string>` |  |

## `OCIOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| compartment_id | 是 | `string` | minLength = 1 |
| dialect | 否 | `"generic" \| "cohere" \| "google" \| "openai" \| "meta"` | default = "generic" |
| auth_mode | 否 | `"api_key" \| "security_token" \| "profile"` | default = "api_key" |
| config_file | 否 | `(string \| null)` | default = null |
| profile | 否 | `string` | default = "DEFAULT" · minLength = 1 |

## `Operation`

额外属性 `true` · 条件 oneOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| invocation_id | 否 | [Id](#id) 或 `null` |  |
| generation | 否 | `integer` 或 `null` |  |
| action_digest | 是 | [Digest](#digest) |  |
| normalized_action | 是 | [JsonObject](#jsonobject) |  |
| target | 是 | [JsonObject](#jsonobject) |  |
| execution_context | 是 | [ExecutionContext](#executioncontext) |  |
| status | 是 | `"not_started" \| "running" \| "succeeded" \| "failed" \| "unknown"` |  |
| result | 否 | [JsonValue](#jsonvalue) |  |
| edited_from_approval_id | 否 | `string` 或 `null` | 本操作由编辑哪一项已被替换的审批参数产生。 |
| permission_epoch | 否 | `integer` | default = 0 · minimum = 0 |

## `OperationPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Operation](#operation) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `OperationResolution`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 否 | `string` 或 `null` | 准备证据、重放和提交之前核对所提供的数据库代次。<br>default = null · minLength = 1 |
| expected_version | 是 | `integer` | minimum = 1 |
| action_digest | 是 | [Digest](#digest) |  |
| outcome | 是 | `"confirmed_succeeded" \| "confirmed_not_executed" \| "abort"` |  |
| evidence_artifact_ids | 是 | [Id](#id) 数组 | minItems = 1 |
| result | 否 | [JsonValue](#jsonvalue) | 确认成功需提交匹配冻结目标的回执。Gist 与 Git 作业分别使用 ShareJobResult、GitJobResult，核对可见性或分支及预期提交。MCP 必须引用本次工具的原生 ToolMessage，交互轮还须提供 input_required 和支持的结果产物。变更应用核对 file_id、applied 状态和含值类型的完整 after_state。进程可显式提交 null 表示未知，否则核对进程、退出码、结束原因、输出、所属快照清单与文件内容。工作副本操作核对路径、摘要、前后快照和产物，目录删除还核对原树摘要和删除项数。外部文件核对根目录、预期内容、写入或编辑结果及前后产物。缺失项须按契约明确标为不可用，已提供的引用始终核验。核对不重新执行操作、不补造快照、不接触当前外部文件。上传证据生成带来源的正式产物，返回值可能不同于输入。无效回执返回 422 并保持未知状态。完整分支条件见 OpenAPI 原文。 |
| note | 是 | `string` | minLength = 1 |

## `OutcomeRequirement`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | pattern = "^criterion:[a-f0-9]{64}$" |
| requirement | 是 | `string` | minLength = 1 · maxLength = 2048 |
| kind | 是 | `"behavior" \| "touch" \| "navigation" \| "editing" \| "transaction" \| "data_semantics" \| "backup_restore" \| "appearance" \| "documentation"` |  |
| viewport | 否 | `"any" \| "desktop" \| "narrow"` | default = "any" |
| persistent | 否 | `boolean` | default = false |

## `OutputRate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| invocation_id | 否 | `(string \| null)` | default = null |
| mode | 是 | `"realtime" \| "average"` |  |
| tokens_per_second | 否 | `(number \| null)` | default = null |
| estimated | 是 | `boolean` |  |
| incomplete | 否 | `boolean` | default = false |
| output_tokens | 否 | `integer` 或 `null` | default = null |
| model_duration_ms | 否 | `number` | default = 0 · minimum = 0 |
| model_calls | 否 | `integer` | default = 0 · minimum = 0 |
| window_ms | 否 | `integer` | default = 3000 |
| refresh_ms | 否 | `integer` | default = 1000 |
| sampled_at | 是 | `string` | format = "date-time" |
| model_activity | 否 | [ModelActivity](#modelactivity) 或 `null` | 实时模型活动，已安排的重试另存于消息历史。<br>default = null |

</details>

<a id="group-p"></a>

<details>
<summary>P · 28</summary>

## `Permission`

类型 `"workspace_readonly" \| "workspace_full" \| "full"`

## `PhaseEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"phase.change"` |  |
| payload | 是 | [PhaseEventPayload](#phaseeventpayload) |  |

## `PhaseEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| intent | 否 | [IntentDecision](#intentdecision) 或 `null` |  |
| details | 否 | `{ [key: string]: unknown }` |  |
| phase | 是 | `"context" \| "intent" \| "execute" \| "verify" \| "fix" \| "response"` |  |
| iteration | 是 | `integer` | minimum = 0 |
| status | 是 | `"started" \| "completed" \| "skipped" \| "failed"` |  |
| reason | 否 | `(string \| null)` |  |
| generation | 否 | `integer` 或 `null` | default = null · minimum = 1 |

## `PhaseSummary`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| intent | 否 | [IntentDecision](#intentdecision) 或 `null` | default = null |
| details | 否 | `{ [key: string]: unknown }` | default = {} |
| phase | 是 | `"context" \| "intent" \| "execute" \| "verify" \| "fix" \| "response"` |  |
| iteration | 是 | `integer` | minimum = 0 |
| status | 是 | `"started" \| "completed" \| "skipped" \| "failed"` |  |
| reason | 否 | `(string \| null)` |  |
| usage | 是 | [Usage](#usage) |  |
| generation | 否 | `integer` 或 `null` | default = null · minimum = 1 |

## `PipelineSettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 否 | `boolean` | default = true |
| intent | 否 | `"auto" \| "always" \| "off"` | default = "auto" |
| intent_model_ref | 否 | `(string \| null)` | default = null |
| verification | 否 | [VerificationSettings](#verificationsettings) |  |

## `Plugin`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| name | 是 | `string` |  |
| package_version | 是 | `string` |  |
| package_digest | 是 | [Digest](#digest) |  |
| source | 是 | [ResourceSource](#resourcesource) |  |
| enabled | 是 | `boolean` |  |
| environment_id | 否 | [Id](#id) 或 `null` |  |
| components | 是 | [ResourceSource](#resourcesource) 数组 |  |
| status | 是 | `"installed" \| "disabled" \| "unavailable"` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `PluginPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Plugin](#plugin) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `PluginPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 是 | `boolean` |  |

## `Process`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| joint_browser | 否 | [HyperBrowserObservation](#hyperbrowserobservation) 或 `null` |  |
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| run_id | 是 | [Id](#id) 或 `null` |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| invocation_id | 否 | [Id](#id) 或 `null` |  |
| operation_id | 是 | [Id](#id) |  |
| generation | 是 | `integer` 或 `null` |  |
| execution_context | 是 | [ExecutionContext](#executioncontext) |  |
| command_digest | 是 | [Digest](#digest) |  |
| status | 是 | `"starting" \| "running" \| "stopping" \| "exited" \| "failed" \| "recovery_required"` |  |
| started_at | 否 | `(string \| null)` |  |
| finished_at | 否 | `(string \| null)` |  |
| exit_code | 是 | `integer` 或 `null` |  |
| termination_reason | 是 | `("completed" \| "cancelled" \| "timeout" \| "budget" \| "error" \| "unknown" \| null)` |  |
| stdout_artifact_id | 是 | [Id](#id) 或 `null` |  |
| stderr_artifact_id | 是 | [Id](#id) 或 `null` |  |
| output_cursor | 是 | [Cursor](#cursor) 或 `null` |  |

## `ProcessOutputEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"process.output"` |  |
| payload | 是 | [ProcessOutputEventPayload](#processoutputeventpayload) |  |

## `ProcessOutputEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| process_id | 是 | [Id](#id) |  |
| stream | 是 | `"stdout" \| "stderr"` |  |
| output_offset | 是 | `integer` | minimum = 0 |
| text | 是 | `string` |  |
| artifact_id | 是 | [Id](#id) |  |

## `ProcessPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Process](#process) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `ProcessStatusEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"process.status"` |  |
| payload | 是 | [ProcessStatusEventPayload](#processstatuseventpayload) |  |

## `ProcessStatusEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| process_id | 是 | [Id](#id) |  |
| version | 是 | `integer` | minimum = 1 |
| status | 是 | `"starting" \| "running" \| "stopping" \| "exited" \| "failed" \| "recovery_required"` |  |
| exit_code | 是 | `integer` 或 `null` |  |
| termination_reason | 否 | `(string \| null)` |  |

## `ProcessStop`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `integer` | minimum = 1 |
| expected_generation | 是 | `integer` 或 `null` |  |
| reason | 否 | `string` |  |

## `Provider`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| definition | 是 | [ProviderDefinition](#providerdefinition) |  |
| source | 是 | [ResourceSource](#resourcesource) |  |
| enabled | 是 | `boolean` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `ProviderCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 是 | [ProviderDefinition](#providerdefinition) |  |
| write_scope | 是 | [WriteScope](#writescope) |  |
| enabled | 否 | `boolean` | default = false |

## `ProviderDefinition`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength = 1 |
| protocol | 是 | `"openai_chat" \| "openai_responses" \| "anthropic_messages" \| "google_genai" \| "ollama_chat" \| "cohere_chat" \| "contextual_generate" \| "runpod_jobs" \| "kinetica_sql" \| "google_vertex" \| "anthropic_vertex" \| "bedrock_converse" \| "watsonx_chat" \| "oci_chat" \| "oci_deployment" \| "apple_foundation" \| "kalibr_router" \| "spendguard"` |  |
| integration_id | 否 | `(string \| null)` | 可选的内置类型，省略时保留自定义协议配置。<br>default = null |
| sdk_runtime_ref | 否 | `(string \| null)` | 历史 SDK 引用，可选。原生适配器无需安装或运行 SDK。<br>default = null |
| base_url | 是 | `string` | format = "uri" |
| azure_openai | 否 | [AzureOpenAIOptions](#azureopenaioptions) 或 `null` | 仅 AzureChatOpenAI 必需。模型名称对应部署。<br>default = null |
| shroud | 否 | [ShroudOptions](#shroudoptions) 或 `null` | 仅 1Claw 必需，credential_ref 标识智能体 API 密钥。<br>default = null |
| cloudflare | 否 | [CloudflareOptions](#cloudflareoptions) 或 `null` | 仅 Cloudflare Workers AI 必需，标识账号路由。<br>default = null |
| credential_ref | 否 | `(string \| null)` | default = null |
| watsonx | 否 | [WatsonxOptions](#watsonxoptions) 或 `null` | default = null |
| oci | 否 | [OCIOptions](#ocioptions) 或 `null` | default = null |
| cloud_identity | 否 | [CloudIdentityOptions](#cloudidentityoptions) 或 `null` | default = null |
| kalibr | 否 | [KalibrOptions](#kalibroptions) 或 `null` | default = null |
| spendguard | 否 | [SpendGuardOptions](#spendguardoptions) 或 `null` | default = null |
| bedrock | 否 | [BedrockOptions](#bedrockoptions) 或 `null` | 仅 ChatBedrock 必需，明确选择 AWS 区域。<br>default = null |
| vertex | 否 | [VertexOptions](#vertexoptions) 或 `null` | 仅 Vertex 必需，固定项目、区域和 API 版本。<br>default = null |
| abso | 否 | [AbsoOptions](#absooptions) 或 `null` | 仅 ChatAbso 必需，选择两个上游路由候选。<br>default = null |
| model_profiles | 是 | [ModelProfile](#modelprofile) 数组 |  |
| embedding_profile | 否 | [EmbeddingProfile](#embeddingprofile) 或 `null` | default = null |
| fallback_model_refs | 否 | `Array<string>` |  |

## `ProviderIntegration`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | pattern = "^[a-z0-9][a-z0-9-]{0,79}$" |
| name | 是 | `string` |  |
| built_in | 否 | `true` | default = true |
| kind | 是 | `"native_sdk" \| "protocol" \| "alias"` |  |
| package | 是 | `string` | 原生集成包标识。不能据此安装或推断依赖兼容性。 |
| import_path | 是 | `string` |  |
| documentation_url | 是 | `string` | format = "uri" |
| implementation_status | 是 | `"available" \| "pending"` | 适配器实现状态。凭据、服务就绪和联网实测需另行确认。 |
| supported_protocols | 是 | `Array<"openai_chat" \| "openai_responses" \| "anthropic_messages" \| "google_genai" \| "ollama_chat" \| "cohere_chat" \| "contextual_generate" \| "runpod_jobs" \| "kinetica_sql" \| "google_vertex" \| "anthropic_vertex" \| "bedrock_converse" \| "watsonx_chat" \| "oci_chat" \| "oci_deployment" \| "apple_foundation" \| "kalibr_router" \| "spendguard">` | 当前可执行的受管协议。待适配时为空，不会自动替换协议。 |
| default_base_urls | 否 | `{ [key: string]: string }` | 建议的公共根地址。不会自动连接或覆盖显式配置。 |
| alias_of | 否 | `(string \| null)` | default = null |
| constraints | 否 | `Array<string>` |  |

## `ProviderIntegrationCatalog`

内置类型的完整有限清单。无需分页、导入 SDK、发现模型或联网。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| revision | 是 | `string` |  |
| source_url | 是 | `string` | format = "uri" |
| items | 是 | [ProviderIntegration](#providerintegration) 数组 |  |

## `ProviderPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Provider](#provider) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `ProviderPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 否 | [ProviderDefinition](#providerdefinition) |  |
| enabled | 否 | `boolean` |  |

## `ProviderScopeMigration`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| write_scope | 是 | [WriteScope](#writescope) |  |
| preview_digest | 是 | `string` | minLength = 1 |
| copy_credentials | 否 | `boolean` | default = false |

## `ProviderScopeMigrationResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| provider | 是 | [Provider](#provider) |  |
| previous_provider_id | 是 | `string` |  |
| updated_session_ids | 否 | `Array<string>` |  |
| copied_credential_ids | 否 | `Array<string>` |  |

## `ProviderScopePreview`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| provider_id | 是 | `string` |  |
| source_scope | 是 | [WriteScope](#writescope) |  |
| target_scope | 是 | [WriteScope](#writescope) |  |
| digest | 是 | `string` |  |
| credential_copies | 否 | `Array<string>` |  |
| session_ids | 否 | `Array<string>` |  |
| configuration_paths | 否 | `Array<string>` |  |
| blockers | 否 | `Array<string>` |  |

## `ProviderScopeTarget`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| write_scope | 是 | [WriteScope](#writescope) |  |

## `ProviderTest`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| model_ref | 否 | `string` |  |
| test_kind | 否 | `"chat" \| "embedding"` | default = "chat" |

## `ProviderTestJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"provider_test"` |  |
| provider_id | 是 | [Id](#id) |  |
| test_kind | 是 | `"chat" \| "embedding"` |  |
| valid | 是 | `boolean` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |
| usage | 是 | [Usage](#usage) |  |

</details>

<a id="group-r"></a>

<details>
<summary>R · 26</summary>

## `RecordedFileChange`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| kind | 是 | `"add" \| "modify" \| "delete"` |  |
| before_hash | 否 | `(string \| null)` |  |
| after_hash | 否 | `(string \| null)` |  |
| before_artifact_id | 否 | `(string \| null)` |  |
| after_artifact_id | 否 | `(string \| null)` |  |
| continuous | 否 | `boolean` | default = true |
| added_lines | 否 | `integer` 或 `null` |  |
| deleted_lines | 否 | `integer` 或 `null` |  |
| line_stats_unavailable | 否 | `(string \| null)` |  |

## `RecoveryEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"recovery.required"` |  |
| payload | 是 | [RecoveryEventPayload](#recoveryeventpayload) |  |

## `RecoveryEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| operation_ids | 是 | [Id](#id) 数组 |  |
| reason | 是 | `string` |  |
| available_actions | 是 | `Array<"reconcile" \| "resume" \| "abort">` |  |

## `Reducer`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"replace" \| "merge_disjoint" \| "unique_by_id"` |  |
| id_field | 否 | `string` | default = "id" |

## `ResourceSource`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scope | 是 | `"builtin" \| "user_common" \| "user_zeek" \| "workspace_common" \| "workspace_zeek" \| "plugin"` |  |
| scope_id | 否 | [Id](#id) 或 `null` |  |
| path | 否 | `(string \| null)` |  |
| qualified_name | 是 | `string` |  |
| writable | 是 | `boolean` |  |
| digest | 否 | [Digest](#digest) 或 `null` |  |

## `ResumePreview`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | minLength = 1 |
| version | 否 | `integer` | default = 1 · minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| preview_id | 是 | `string` |  |
| side_effects | 是 | [Operation](#operation) 数组 |  |
| file_differences | 是 | [ChangeFile](#changefile) 数组 |  |
| source_run_id | 是 | `string` |  |
| source_version | 是 | `integer` | minimum = 1 |
| session_id | 是 | `string` |  |
| checkpoint_ref | 是 | [CheckpointRef](#checkpointref) |  |
| checkpoint_generation | 是 | `integer` | minimum = 1 |
| impact_digest | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| expires_at | 是 | `string` | format = "date-time" |
| filesystem_action | 否 | `"keep_current_copy"` | default = "keep_current_copy" |
| working_copy_id | 否 | `(string \| null)` | default = null |
| current_snapshot_id | 否 | `(string \| null)` | default = null |
| comparison_snapshot_id | 否 | `(string \| null)` | default = null |
| comparison_kind | 是 | `"run_baseline" \| "copy_baseline" \| "no_workspace"` |  |
| changed_paths | 否 | `Array<string>` |  |
| prior_operation_ids | 否 | `Array<string>` |  |
| warnings | 否 | `Array<string>` |  |

## `ResumePreviewCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| checkpoint_ref | 是 | [CheckpointRef](#checkpointref) |  |
| expected_generation | 是 | `integer` | minimum = 1 |

## `Run`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default = null |
| harness_mode_source | 否 | `("draft" \| "workspace" \| "user" \| "default" \| null)` | default = null |
| pending_hyper_adoption | 否 | `(string \| null)` | 已选工单等待原生执行边界。选择本身不授予执行权限。 |
| execution_limit_ref | 否 | `(string \| null)` |  |
| execution_limit | 否 | [RunExecutionLimit](#runexecutionlimit) 或 `null` |  |
| awaiting_children | 否 | `boolean` | 协调方等待后台子任务进展，本次运行仍然活跃。<br>default = false |
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| turn_id | 是 | [Id](#id) |  |
| session_id | 是 | [Id](#id) |  |
| status | 是 | [RunStatus](#runstatus) |  |
| reason | 否 | `string` | 可公开的最新运行状态原因，重新加载快照后仍保留。 |
| generation | 是 | `integer` | minimum = 1 |
| thread_id | 是 | [Id](#id) |  |
| workflow_version_id | 否 | [Id](#id) 或 `null` |  |
| config_digest | 是 | [Digest](#digest) |  |
| graph_version | 是 | `string` |  |
| elapsed_ms | 是 | `integer` | minimum = 0 |
| prior_elapsed_ms | 否 | `integer` | 之前各安全交接段累计的活动时间。仅在显示时加上 elapsed_ms。<br>default = 0 · minimum = 0 |
| checkpoint_ref | 否 | [CheckpointRef](#checkpointref) 或 `null` |  |
| checkpoint_sync | 是 | `"unverified" \| "confirmed" \| "mismatch"` |  |
| pending_input_ids | 是 | [Id](#id) 数组 |  |
| pending_approval_ids | 是 | [Id](#id) 数组 |  |
| usage | 是 | [Usage](#usage) |  |
| origin_run_id | 否 | [Id](#id) 或 `null` |  |
| retry_of_run_id | 否 | [Id](#id) 或 `null` |  |
| phases | 是 | [PhaseSummary](#phasesummary) 数组 |  |
| development_id | 否 | `(string \| null)` | default = null |

## `RunAccepted`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_selection_applied | 否 | `boolean` | default = false |
| turn_id | 是 | [Id](#id) |  |
| run_id | 是 | [Id](#id) |  |
| status | 是 | [RunStatus](#runstatus) |  |
| generation | 是 | `integer` | minimum = 1 |
| version | 是 | `integer` | minimum = 1 |
| links | 是 | `{ [key: string]: string }` |  |

## `RunCancel`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `integer` | minimum = 1 |
| expected_generation | 是 | `integer` | minimum = 1 |
| reason | 否 | `string` |  |

## `RunChanges`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| session_id | 是 | `string` |  |
| status | 是 | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |
| revision | 是 | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| files | 是 | [RecordedFileChange](#recordedfilechange) 数组 |  |
| total | 是 | `integer` | minimum = 0 |
| next_offset | 否 | `integer` 或 `null` |  |
| unknown_operations | 否 | `integer` | default = 0 · minimum = 0 |
| active_operations | 否 | `integer` | default = 0 · minimum = 0 |

## `RunEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"run.created" \| "run.status" \| "run.finished"` |  |
| payload | 是 | [RunEventPayload](#runeventpayload) |  |

## `RunEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| awaiting_children | 否 | `boolean` | 区分等待后台子任务和无状态变化的运行心跳。 |
| status | 是 | [RunStatus](#runstatus) |  |
| reason | 否 | `(string \| null)` |  |
| version | 是 | `integer` | minimum = 1 |

## `RunExecutionLimit`

由宿主签发，与运行及原始授权绑定的权限上限。

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| development_history_only | 否 | `boolean` | 将自动引入的会话历史限制在本次独立开发内。<br>default = false |
| source_passages_verified | 否 | `boolean` | default = false |
| allowed_model_routes | 否 | `({ [key: string]: string } \| null)` |  |
| id | 是 | [Id](#id) |  |
| work_item_id | 是 | [Id](#id) |  |
| mandate_id | 是 | [Id](#id) |  |
| mandate_revision | 是 | `integer` | minimum = 1 |
| permission_level | 是 | `"workspace_readonly" \| "workspace_full" \| "full"` |  |
| authorized_permission | 否 | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| permission_epoch | 否 | `integer` | default = 0 · minimum = 0 |

## `RunInput`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| run_id | 是 | [Id](#id) |  |
| kind | 是 | `"steer" \| "answer"` |  |
| status | 是 | `"pending" \| "applied" \| "rejected" \| "superseded"` |  |
| expected_generation | 是 | `integer` | minimum = 1 |
| applied_generation | 是 | `integer` 或 `null` |  |
| input | 是 | [UserInput](#userinput) |  |
| question_id | 否 | [Id](#id) 或 `null` |  |

## `RunInputCreate`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"steer" \| "answer"` |  |
| input | 是 | [UserInput](#userinput) |  |
| expected_generation | 是 | `integer` | minimum = 1 |
| question_id | 否 | [Id](#id) |  |

## `RunInputPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [RunInput](#runinput) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `RunMetrics`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| run_id | 是 | `string` |  |
| harness_mode | 是 | `("standard" \| "sim" \| null)` |  |
| harness_mode_source | 是 | `("draft" \| "workspace" \| "user" \| "default" \| null)` |  |
| requests | 是 | `integer` | minimum = 0 |
| usage | 是 | [Usage](#usage) |  |
| partial_usage | 否 | 映射值 [UsageSubtotal](#usagesubtotal) |  |
| actor | 是 | 映射值 [UsageBreakdown](#usagebreakdown) |  |
| activity | 是 | 映射值 [UsageBreakdown](#usagebreakdown) |  |
| input_estimates | 是 | `{ [key: string]: (number \| null) }` |  |
| latest_input | 是 | `{ [key: string]: (number \| null) }` |  |
| working_context | 是 | `{ [key: string]: (number \| string) }` |  |

## `RunPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Run](#run) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `RunQuestion`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| run_id | 是 | [Id](#id) |  |
| generation | 是 | `integer` | minimum = 1 |
| status | 是 | `"pending" \| "answer_received" \| "answered" \| "superseded" \| "cancelled"` |  |
| prompt | 是 | `string` |  |
| input_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| reason | 是 | `string` |  |
| input_id | 否 | [Id](#id) 或 `null` |  |

## `RunQuestionPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [RunQuestion](#runquestion) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `RunRecoveryChangedEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"run.recovery.changed"` |  |
| payload | 是 | [RunRecoveryChangedEventPayload](#runrecoverychangedeventpayload) |  |

## `RunRecoveryChangedEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| operation_id | 是 | [Id](#id) |  |
| operation_version | 是 | `integer` | minimum = 1 |
| operation_generation | 是 | `integer` | 签发原操作的运行代次。<br>minimum = 1 |
| status | 是 | `"unknown" \| "succeeded" \| "not_started" \| "failed"` |  |
| source | 是 | `"user" \| "executor"` |  |

## `RunResume`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `integer` | minimum = 1 |
| expected_generation | 是 | `integer` | minimum = 1 |
| action | 是 | `"continue" \| "replay"` |  |
| checkpoint_ref | 是 | [CheckpointRef](#checkpointref) |  |
| resume_values | 否 | [JsonObject](#jsonobject) |  |
| preview_id | 否 | [Id](#id) |  |
| impact_digest | 否 | [Digest](#digest) |  |

## `RunSnapshot`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| snapshot_version | 是 | `integer` | minimum = 1 |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |
| run | 是 | [Run](#run) |  |
| messages | 是 | [Message](#message) 数组 |  |
| approvals | 是 | [Approval](#approval) 数组 |  |
| invocations | 是 | [Invocation](#invocation) 数组 |  |
| checkpoint_sync | 是 | `"unverified" \| "confirmed" \| "mismatch"` |  |
| page_links | 是 | `{ [key: string]: string }` |  |
| questions | 是 | [RunQuestion](#runquestion) 数组 |  |
| inputs | 是 | [RunInput](#runinput) 数组 |  |

## `RunStatus`

类型 `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"`

</details>

<a id="group-s"></a>

<details>
<summary>S · 39</summary>

## `Scope`

类型 `"user" \| "workspace" \| "session"`

## `SearchSettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| provider | 否 | `"tavily" \| "brave"` | default = "tavily" |
| credential_ref | 否 | [Id](#id) 或 `null` |  |
| enabled | 否 | `boolean` | default = true |

## `ServerEvent`

SSE 帧内的一条 JSON 对象。传输格式为 text/event-stream。

类型 [HyperContextEvent](#hypercontextevent) 或 [HyperDispatchEvent](#hyperdispatchevent) 或 [HyperObjectiveEvent](#hyperobjectiveevent) 或 [HyperInputEvent](#hyperinputevent) 或 [HyperConversationEvent](#hyperconversationevent) 或 [HyperTaskEvent](#hypertaskevent) 或 [HyperNotificationEvent](#hypernotificationevent) 或 [RunEvent](#runevent) 或 [AttemptEvent](#attemptevent) 或 [MessageDeltaEvent](#messagedeltaevent) 或 [MessageCompletedEvent](#messagecompletedevent) 或 [MessageFailedEvent](#messagefailedevent) 或 [ToolCallDeltaEvent](#toolcalldeltaevent) 或 [ToolExecutionEvent](#toolexecutionevent) 或 [SubagentEvent](#subagentevent) 或 [PhaseEvent](#phaseevent) 或 [ApprovalEvent](#approvalevent) 或 [InputRequestEvent](#inputrequestevent) 或 [InputProgressEvent](#inputprogressevent) 或 [CheckpointEvent](#checkpointevent) 或 [RecoveryEvent](#recoveryevent) 或 [RunRecoveryChangedEvent](#runrecoverychangedevent) 或 [UsageEvent](#usageevent) 或 [ContextEvent](#contextevent) 或 [MemoryEvent](#memoryevent) 或 [ChangeSetEvent](#changesetevent) 或 [ArtifactEvent](#artifactevent) 或 [JobEvent](#jobevent) 或 [ProcessStatusEvent](#processstatusevent) 或 [ProcessOutputEvent](#processoutputevent) 或 [McpStatusEvent](#mcpstatusevent) 或 [ConfigurationEvent](#configurationevent) 或 [WorkflowNodeEvent](#workflownodeevent) 或 [FileChangeEvent](#filechangeevent)

## `ServiceSettings`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `"standard" \| "sim"` | default = "standard" |
| available_harness_modes | 否 | `Array<"standard" \| "sim">` |  |
| pipeline | 否 | [PipelineSettings](#pipelinesettings) |  |
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| limits | 是 | [Limits](#limits) |  |
| search | 是 | [SearchSettings](#searchsettings) |  |
| memory | 是 | [MemorySettings](#memorysettings) |  |
| default_model_ref | 否 | `(string \| null)` | 回合、会话、智能体和工作区均未指定模型时采用的服务默认值。<br>default = null |
| allowed_origins | 是 | `Array<string>` |  |
| diagnostics | 否 | [Diagnostic](#diagnostic) 数组 |  |
| exports | 否 | [ExportSettings](#exportsettings) |  |
| working_copies | 否 | [WorkingCopySettings](#workingcopysettings) |  |
| forks | 否 | [ForkSettings](#forksettings) | 服务级分支会话限制，仅用户配置可以设置。 |
| context | 否 | [ContextSettings](#contextsettings) |  |
| installations | 否 | [InstallationSettings](#installationsettings) |  |

## `Session`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| reasoning_effort | 否 | `string` 或 `null` | 主模型的会话覆盖值。null 继承配置默认值，对新受理的运行生效。<br>default = null · pattern = "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "workspace_full" |
| id | 是 | `string` | minLength = 1 |
| version | 否 | `integer` | default = 1 · minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| deleted_at | 否 | `(string \| null)` | default = null |
| purged_at | 否 | `(string \| null)` | default = null |
| deletion_job_id | 否 | `(string \| null)` | default = null |
| workspace_id | 是 | `(string \| null)` |  |
| title | 是 | `string` |  |
| model_ref | 否 | `(string \| null)` | default = null |
| execution_mode | 是 | `"trusted_local" \| "isolated"` |  |
| parent_session_id | 否 | `(string \| null)` | default = null |
| working_copy_id | 否 | `(string \| null)` | default = null |
| active_run_id | 否 | `(string \| null)` | default = null |
| archived | 否 | `boolean` | default = false |
| context_epoch | 否 | `integer` | default = 0 · minimum = 0 |

## `SessionActivity`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | `string` |  |
| can_delete | 是 | `boolean` |  |
| resources | 是 | [SessionActivityItem](#sessionactivityitem) 数组 |  |

## `SessionActivityItem`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `string` |  |
| id | 是 | `string` |  |
| status | 是 | `string` |  |

## `SessionContextWindow`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session_id | 是 | `string` |  |
| run_id | 否 | `(string \| null)` | default = null |
| context_epoch | 是 | `integer` | minimum = 0 |
| context_version | 是 | `integer` | minimum = 0 |
| status | 是 | `"ready" \| "unavailable"` |  |
| model_ref | 否 | `(string \| null)` | default = null |
| estimated_input_tokens | 否 | `integer` 或 `null` | default = null |
| conversation_tokens | 否 | `integer` 或 `null` | default = null |
| system_tokens | 否 | `integer` 或 `null` | default = null |
| tool_tokens | 否 | `integer` 或 `null` | default = null |
| context_window_tokens | 否 | `integer` 或 `null` | default = null |
| output_reserve_tokens | 否 | `integer` 或 `null` | default = null |
| input_capacity_tokens | 否 | `integer` 或 `null` | default = null |
| compression_threshold_tokens | 否 | `integer` 或 `null` | default = null |
| error_margin_tokens | 否 | `integer` 或 `null` | default = null |
| expected_growth_tokens | 否 | `integer` 或 `null` | default = null |
| compaction_recommended | 否 | `boolean` | default = false |
| context_window_kind | 否 | `"shared" \| "input"` | default = "shared" |
| remaining_tokens | 否 | `integer` 或 `null` | default = null |
| automatic_compression | 是 | `boolean` |  |
| overhead_observed | 否 | `boolean` | default = false |
| diagnostics | 否 | [Diagnostic](#diagnostic) 数组 |  |

## `SessionDeleteJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"session_delete"` | default = "session_delete" |
| session_id | 是 | `string` | minLength = 1 |
| deleted_messages | 否 | `integer` | default = 0 · minimum = 0 |
| retained_shared_messages | 否 | `integer` | default = 0 · minimum = 0 |
| deleted_artifacts | 否 | `integer` | default = 0 · minimum = 0 |
| deleted_snapshots | 否 | `integer` | default = 0 · minimum = 0 |
| deleted_blobs | 否 | `integer` | default = 0 · minimum = 0 |
| deleted_working_copies | 否 | `integer` | default = 0 · minimum = 0 |

## `SessionFromMessage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default = null |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | 原子选择首个任务的验收策略，权限保持不变。<br>default = null |
| reasoning_effort | 否 | `string` 或 `null` | 主模型的会话覆盖值，null 继承配置默认值。<br>default = null · pattern = "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "workspace_full" |
| workspace_id | 是 | `(string \| null)` |  |
| execution_mode | 是 | `"trusted_local" \| "isolated"` |  |
| input | 是 | [UserInput](#userinput) |  |
| model_ref | 否 | `(string \| null)` | default = null |

## `SessionPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Session](#session) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `SessionPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 否 | `string` | 为空闲的无项目会话绑定工作区。不能修改既有绑定或冻结的运行配置，不允许 null。<br>minLength = 1 |
| reasoning_effort | 否 | `string` 或 `null` | 省略保留会话偏好，null 恢复所选模型默认值。对新受理的运行生效。<br>pattern = "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | 立即用于本会话后续工具派发，包括活跃的委派任务。其他会话不受影响。 |
| title | 否 | `string` |  |
| model_ref | 否 | `(string \| null)` |  |
| archived | 否 | `boolean` |  |

## `SessionStarted`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| session | 是 | [Session](#session) |  |
| run | 是 | [RunAccepted](#runaccepted) |  |
| title_job_id | 否 | `(string \| null)` | default = null |

## `SessionStop`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| expected_version | 是 | `integer` | minimum = 1 |

## `SessionTitleJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"session_title"` | default = "session_title" |
| session_id | 是 | `string` | minLength = 1 |
| title | 是 | `string` |  |
| applied | 否 | `boolean` | default = false |
| usage | 否 | [Usage](#usage) |  |

## `SessionTree`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| root_session_id | 是 | `string` | minLength = 1 |
| sessions | 是 | [Session](#session) 数组 |  |
| snapshot_cursor | 是 | `string` | minLength = 1 |

## `SettingsPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `"standard" \| "sim"` |  |
| pipeline | 否 | [PipelineSettings](#pipelinesettings) |  |
| limits | 否 | [Limits](#limits) |  |
| search | 否 | [SearchSettings](#searchsettings) |  |
| memory | 否 | [MemorySettings](#memorysettings) |  |
| default_model_ref | 否 | `(string \| null)` | 省略保留默认值，null 清除后续回合的默认值。 |
| allowed_origins | 否 | `Array<string>` |  |
| exports | 否 | [ExportSettings](#exportsettings) |  |
| working_copies | 否 | [WorkingCopySettings](#workingcopysettings) |  |
| forks | 否 | [ForkSettings](#forksettings) | 服务级分支会话限制，仅用户配置可以设置。 |
| context | 否 | [ContextSettings](#contextsettings) |  |
| installations | 否 | [InstallationSettings](#installationsettings) |  |

## `ShareCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| preview_id | 是 | [Id](#id) |  |
| content_digest | 是 | [Digest](#digest) |  |
| visibility | 否 | `"public" \| "secret"` | default = "public" |
| credential_ref | 是 | [Id](#id) |  |

## `ShareJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"share"` |  |
| gist_id | 是 | `string` |  |
| gist_url | 是 | `string` | format = "uri" |
| visibility | 是 | `"public" \| "secret"` |  |

## `SharePreview`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| preview_id | 是 | [Id](#id) |  |
| visibility | 是 | `"public" \| "secret"` | default = "public" |
| content_digest | 是 | [Digest](#digest) |  |
| files | 是 | `Array<{ "name": string; "content": string; [key: string]: unknown }>` |  |
| excluded_artifact_ids | 是 | [Id](#id) 数组 |  |
| expires_at | 是 | `string` | format = "date-time" |
| description | 否 | `string` | default = "" |

## `SharePreviewCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| visibility | 否 | `"public" \| "secret"` | default = "public" |
| description | 否 | `string` |  |
| options | 是 | [ExportOptions](#exportoptions) |  |

## `ShroudOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| agent_id | 是 | `string` | pattern = "^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$" |
| upstream_provider | 是 | `string` | pattern = "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$" |

## `Skill`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| definition | 是 | [SkillDefinition](#skilldefinition) |  |
| source | 是 | [ResourceSource](#resourcesource) |  |
| enabled | 是 | `boolean` |  |
| resource_paths | 是 | `Array<string>` |  |
| overridden_sources | 否 | [ResourceSource](#resourcesource) 数组 |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `SkillCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 是 | [SkillDefinition](#skilldefinition) |  |
| write_scope | 是 | [WriteScope](#writescope) |  |
| enabled | 否 | `boolean` | default = true |

## `SkillDefinition`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength = 1 · maxLength = 64 · pattern = "^[a-z0-9]+(?:-[a-z0-9]+)*$" |
| description | 是 | `string` | minLength = 1 · maxLength = 1024 |
| body | 是 | `string` |  |
| license | 否 | `string` |  |
| compatibility | 否 | `string` | minLength = 1 · maxLength = 500 |
| metadata | 否 | `{ [key: string]: string }` |  |
| allowed_tools | 否 | `Array<string>` |  |
| when_to_use | 否 | `string` |  |

## `SkillPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Skill](#skill) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `SkillPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 否 | [SkillDefinition](#skilldefinition) |  |
| enabled | 否 | `boolean` |  |

## `SkillValidation`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| definition | 是 | [SkillDefinition](#skilldefinition) |  |
| directory_name | 否 | `string` |  |

## `SourceReference`

类型 `({ "kind": "local"; "path": string } \| { "kind": "git"; "url": string; "ref"?: (string \| null) } \| { "kind": "artifact"; "artifact_id": Schemas["Id"] })`

## `SpendGuardOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| model_ref | 是 | `string` | minLength = 1 |
| tenant_id | 是 | `string` | minLength = 1 |
| socket_path | 是 | `string` | minLength = 1 |
| budget_id | 是 | `string` | minLength = 1 |
| window_instance_id | 是 | `string` | minLength = 1 |
| unit | 是 | 映射值 [JsonValue](#jsonvalue) |  |
| pricing | 是 | 映射值 [JsonValue](#jsonvalue) |  |
| claim_amount_atomic | 是 | `string` | pattern = "^[1-9][0-9]{0,29}$" |

## `StartupRecoveryProgress`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| phase | 是 | `"checking" \| "completed"` |  |
| total | 是 | `integer` | minimum = 0 |
| remaining | 是 | `integer` | minimum = 0 |
| needs_review | 是 | `integer` | minimum = 0 |

## `StdioConnectionConfig`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| transport | 是 | `"stdio"` |  |
| command | 是 | `string` | minLength = 1 |
| args | 否 | `Array<string>` |  |
| env | 否 | `{ [key: string]: string }` |  |
| cwd | 否 | `string` |  |
| execution_mode | 是 | [ExecutionMode](#executionmode) |  |
| trusted_host | 否 | `boolean` | default = false |
| workspace_access | 否 | `"workspace_readonly" \| "workspace_full"` | 隔离 stdio 的挂载上限。可写挂载要求会话和智能体均有写权限。此字段不提供受信任宿主进程的操作系统级沙箱。<br>default = "workspace_readonly" |
| network_targets | 否 | [NetworkTarget](#networktarget) 数组 | 隔离 stdio 已核准的出站目标。空列表表示没有出站代理。<br>default = [] · maxItems = 64 |

## `SubagentEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"subagent.event"` |  |
| payload | 是 | [SubagentEventPayload](#subagenteventpayload) |  |

## `SubagentEventPayload`

类型 `({ "kind": "invocation"; "invocation_id": Schemas["Id"]; "parent_invocation_id": (Schemas["Id"] \| null); "agent_name": (string \| null); "status": Schemas["RunStatus"]; "summary": (string \| null); "context_url": string } \| { "kind": "task"; "action": "cancel_requested"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "status": "queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"; "revision": number } \| ({ "kind": "message"; "action": "message_queued" \| "message_delivered"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "message_id": (Schemas["Id"] \| null); "message_cursor": number }))`

## `SubagentInvocationEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"invocation"` |  |
| invocation_id | 是 | [Id](#id) |  |
| parent_invocation_id | 是 | [Id](#id) 或 `null` |  |
| agent_name | 是 | `(string \| null)` |  |
| status | 是 | [RunStatus](#runstatus) |  |
| summary | 是 | `(string \| null)` |  |
| context_url | 是 | `string` | format = "uri-reference" |

## `SubagentMessageEventPayload`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"message"` |  |
| action | 是 | `"message_queued" \| "message_delivered"` |  |
| task_id | 是 | [Id](#id) |  |
| development_id | 是 | [Id](#id) |  |
| message_id | 是 | [Id](#id) 或 `null` | 单独排队的消息 ID，累计送达确认取 null。 |
| message_cursor | 是 | `integer` | 排队消息序号或持久检查点的累计送达游标。<br>minimum = 1 |

## `SubagentTaskEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"task"` |  |
| action | 是 | `"cancel_requested"` |  |
| task_id | 是 | [Id](#id) |  |
| development_id | 是 | [Id](#id) |  |
| status | 是 | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` |  |
| revision | 是 | `integer` | minimum = 1 |

## `SubgraphNode`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| type | 是 | `"subgraph"` |  |
| input_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | 是 | 映射值 [Binding](#binding) |  |
| permission | 否 | [Permission](#permission) |  |
| timeout_seconds | 否 | `integer` | minimum = 1 |
| on_error | 否 | [ErrorPolicy](#errorpolicy) |  |
| state_writes | 否 | [JsonObject](#jsonobject) |  |
| workflow_ref | 是 | `string` | minLength = 1 |
| workflow_digest | 是 | [Digest](#digest) |  |
| join | 否 | `"all" \| "any"` | 存在多个前向前驱时必填。声明的循环回边单独处理。 |

## `SynthesisCitation`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | [HyperReportReference](#hyperreportreference) |  |
| quote | 是 | `string` | minLength = 1 |
| claim_numbers | 否 | `Array<number>` |  |

</details>

<a id="group-t"></a>

<details>
<summary>T · 9</summary>

## `ToolCallDeltaEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"tool_call.delta"` |  |
| payload | 是 | [ToolCallDeltaEventPayload](#toolcalldeltaeventpayload) |  |

## `ToolCallDeltaEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| message_id | 否 | [Id](#id) |  |
| block_id | 否 | [Id](#id) |  |
| tool_call_id | 是 | [Id](#id) |  |
| operation_id | 否 | [Id](#id) 或 `null` |  |
| tool_name | 是 | `string` |  |
| delta_index | 是 | `integer` | minimum = 0 |
| arguments_delta | 是 | `string` |  |
| arguments_reset | 否 | `boolean` | 为真时替换保存的参数文本，否则追加 arguments_delta。<br>default = false |
| source | 否 | `"stream" \| "final"` | 原生增量输出或由已完成的模型输出补齐的内容。 |

## `ToolExecutionEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"tool.execution"` |  |
| payload | 是 | [ToolExecutionEventPayload](#toolexecutioneventpayload) |  |

## `ToolExecutionEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| tool_call_id | 是 | [Id](#id) |  |
| operation_id | 是 | [Id](#id) 或 `null` | 只读工具或登记有副作用的操作前已被拒绝的调用取 null。 |
| tool_name | 是 | `string` |  |
| status | 是 | `"not_started" \| "running" \| "succeeded" \| "failed" \| "unknown"` |  |
| input | 否 | [JsonObject](#jsonobject) |  |
| output | 否 | [JsonValue](#jsonvalue) |  |
| output_artifact_id | 否 | [Id](#id) 或 `null` |  |
| error | 否 | [Diagnostic](#diagnostic) 或 `null` |  |

## `ToolPermissionSettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| automatic_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "workspace_full" |
| max_level | 否 | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "full" |
| allowed_tools | 否 | `(Array<string> \| null)` | default = null · uniqueItems = true |

## `Turn`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| session_id | 是 | [Id](#id) |  |
| ordinal | 是 | `integer` | minimum = 1 |
| status | 是 | `"queued" \| "active" \| "completed" \| "failed" \| "cancelled"` |  |
| input | 是 | [UserInput](#userinput) |  |
| effective_run_id | 是 | [Id](#id) 或 `null` |  |

## `TurnCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `("standard" \| "sim" \| null)` | default = null |
| verification_policy_target | 否 | [VerificationPolicyTarget](#verificationpolicytarget) 或 `null` | default = null |
| verification_strategy | 否 | `("standard" \| "goal" \| null)` | 新受理任务的初始策略，已有任务使用带版本的 Goal 控制。<br>default = null |
| input | 是 | [UserInput](#userinput) |  |
| model_ref | 否 | `(string \| null)` |  |
| busy_action | 否 | `"reject" \| "queue"` | default = "queue" |
| development_action | 否 | `"auto" \| "new" \| "continue"` | default = "auto" |
| development_id | 否 | `(string \| null)` | default = null |

## `TurnPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Turn](#turn) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `TurnRetry`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| retry_of_run_id | 是 | [Id](#id) |  |
| model_ref | 否 | `(string \| null)` |  |

</details>

<a id="group-u"></a>

<details>
<summary>U · 9</summary>

## `UnknownOperationPage`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| database_epoch | 是 | `string` | minLength = 1 |
| has_running_operations | 否 | `boolean` | 原生操作或其所属进程仍在运行，暂不能继续。<br>default = false |
| items | 是 | [UnknownOperationReference](#unknownoperationreference) 数组 |  |
| next_cursor | 否 | `string` 或 `null` | default = null |

## `UnknownOperationReference`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | [Id](#id) |  |
| created_at | 是 | `string` | format = "date-time" |
| version | 是 | `integer` | minimum = 1 |
| generation | 是 | `integer` | minimum = 1 |
| action_digest | 是 | [Digest](#digest) |  |
| tool | 否 | `string` 或 `null` | default = null |

## `Usage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| cache_read_tokens | 否 | `integer` 或 `null` | input_tokens 中报告的缓存读取量。不可用时省略。 |
| cache_creation_tokens | 否 | `integer` 或 `null` | input_tokens 中报告的缓存写入量。不可用时省略。 |
| reasoning_tokens | 否 | `integer` 或 `null` | output_tokens 中报告的推理量。不可用时省略。 |
| input_tokens | 否 | `integer` 或 `null` |  |
| output_tokens | 否 | `integer` 或 `null` |  |
| total_tokens | 否 | `integer` 或 `null` |  |
| cost_amount | 否 | `(number \| null)` |  |
| currency | 否 | `(string \| null)` |  |
| estimated | 是 | `boolean` |  |
| source | 是 | `"provider" \| "local_estimate" \| "unavailable"` |  |

## `UsageBreakdown`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| requests | 是 | `integer` | minimum = 0 |
| input_tokens | 是 | `integer` 或 `null` |  |
| output_tokens | 是 | `integer` 或 `null` |  |
| total_tokens | 是 | `integer` 或 `null` |  |
| cache_read_tokens | 是 | `integer` 或 `null` |  |
| cache_creation_tokens | 是 | `integer` 或 `null` |  |
| reasoning_tokens | 是 | `integer` 或 `null` |  |
| partial_usage | 否 | 映射值 [UsageSubtotal](#usagesubtotal) |  |

## `UsageEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"token.usage"` |  |
| payload | 是 | [UsageEventPayload](#usageeventpayload) |  |

## `UsageEventPayload`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| model_ref | 否 | `(string \| null)` | 本次尝试配置的模型。非模型尝试或无元数据时为 null。 |
| usage_record_id | 是 | [Id](#id) |  |
| usage | 是 | [Usage](#usage) |  |
| cumulative | 是 | `boolean` |  |

## `UsageSubtotal`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| known_sum | 是 | `integer` | minimum = 0 |
| reported_requests | 是 | `integer` | minimum = 1 |

## `UserInput`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| content_blocks | 是 | [InputBlock](#inputblock) 数组 | minItems = 1 |
| attachments | 否 | [Id](#id) 数组 | default = [] · uniqueItems = true |
| mentioned_agents | 否 | `Array<string>` | 回合和跟进指令强制指定的专家引用。回答问题时不能新增专家。<br>default = [] · uniqueItems = true |
| selected_skill_ids | 否 | `Array<string>` | 主 Agent 处理此输入前明确要求加载的技能资源 ID。<br>uniqueItems = true |

## `UserOutcome`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| requirement | 是 | `string` | 在阅读实现测试前根据用户要求提取的一项独立可核实结果。所需界面和操作分别列项。<br>minLength = 1 · maxLength = 1024 |
| kind | 是 | `"behavior" \| "touch" \| "navigation" \| "editing" \| "transaction" \| "data_semantics" \| "backup_restore" \| "appearance" \| "documentation"` | touch 检查实际触屏操作和可见结果，navigation 从入口到达指定视图，editing 修改已有字段后重新打开，transaction 核对提交后的余额或记录。编辑和交易分开检查。data_semantics 校验合法类型下的非法值和有效边界，backup_restore 从浏览器 JSON 备份恢复损坏的本地记录，appearance 检查渲染布局，documentation 检查文档，behavior 表示其他实际执行行为。 |
| viewports | 是 | `Array<"desktop" \| "narrow">` | 电脑和手机界面分别使用 desktop 和 narrow，各自形成独立要求。与布局无关时留空。<br>maxItems = 2 |
| persistent | 是 | `boolean` | 保存的进度、编辑字段或提交结果是否必须在刷新后保留。 |

</details>

<a id="group-v"></a>

<details>
<summary>V · 7</summary>

## `ValidationResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| valid | 是 | `boolean` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |
| compiled_graph_digest | 否 | [Digest](#digest) 或 `null` |  |
| capabilities | 否 | [JsonObject](#jsonobject) |  |

## `VerificationCheck`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| outcome_requirements | 否 | [OutcomeRequirement](#outcomerequirement) 数组 | maxItems = 40 |
| coverage_requirements | 否 | [CoverageRequirement](#coveragerequirement) 数组 | maxItems = 12 |
| name | 是 | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| executor | 否 | `"command" \| "worker"` | default = "worker" |
| template_ref | 否 | `(string \| null)` | default = null |
| command | 否 | [CommandInput](#commandinput) 或 `null` | default = null |
| stage | 是 | `"test" \| "review" \| "lint"` |  |
| instructions | 是 | `string` | minLength = 1 · maxLength = 32768 |
| paths | 否 | `Array<string>` | maxItems = 256 |
| requires_process | 否 | `boolean` | default = false |
| required | 否 | `boolean` | default = true |
| enabled | 否 | `boolean` | default = true |

## `VerificationPolicy`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| format | 否 | `"zeek.verification-policy/1"` | default = "zeek.verification-policy/1" |
| strategy | 否 | `"standard" \| "goal"` | default = "standard" |
| revision | 否 | `integer` | default = 1 · minimum = 1 |
| source_id | 否 | `(string \| null)` | default = null |

## `VerificationPolicyTarget`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| development_id | 是 | `string` | minLength = 1 |
| expected_revision | 是 | `integer` | minimum = 0 |

## `VerificationReport`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| user_answer | 否 | `(string \| null)` | 用用户的语言简述本项结果和具体限制，不代替整体交付结论。机器标识、回执清单和详细发现保存到其他字段。答复文本不作验收证据。<br>default = null |
| status | 是 | `"passed" \| "failed" \| "blocked" \| "skipped"` |  |
| summary | 是 | `string` | 协调方的简短判断和重要覆盖限制。分项证据写入 acceptance_items，可处理的缺陷写入 findings，避免重复清单、日志和原文。<br>minLength = 1 · maxLength = 32768 |
| findings | 是 | `Array<string>` | 影响必需结果的可修复缺陷，含证据和路径。已完成项放在 acceptance_items，非阻塞限制写入 summary。没有缺陷时无需填写内容。<br>maxItems = 64 |
| affected_paths | 是 | `Array<string>` | maxItems = 256 |
| dependency_paths | 是 | `Array<string>` | maxItems = 1024 |
| process_ids | 是 | `Array<string>` | 支持结论的受管进程回执。通过项只引用已完成且成功的检查。已纠正的测试故障写在摘要中，不得隐去未解决的相关失败。<br>maxItems = 256 |
| acceptance_items | 否 | [AcceptanceEvidence](#acceptanceevidence) 数组 | 各项结果的证据，保留实际依赖和进程 ID，以便局部修复后复用。每项说明一次，不重复整体摘要，不额外申请智能体或测试层次。<br>maxItems = 64 |

## `VerificationSettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| enabled | 否 | `boolean` | default = true |
| automatic | 否 | `boolean` | default = true |
| max_repairs | 否 | `integer` | default = 3 · minimum = 0 · maximum = 3 |
| checks | 否 | [VerificationCheck](#verificationcheck) 数组 | maxItems = 32 |

## `VertexOptions`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| project | 是 | `string` | pattern = "^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$" |
| location | 是 | `string` | pattern = "^[a-z0-9][a-z0-9-]{0,62}$" |
| api_version | 否 | `"v1" \| "v1beta1"` | default = "v1" |

</details>

<a id="group-w"></a>

<details>
<summary>W · 37</summary>

## `WatsonxOptions`

额外属性 `false` · 条件 oneOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| api_version | 是 | `string` | pattern = "^\\d{4}-\\d{2}-\\d{2}$" |
| project_id | 否 | `(string \| null)` | default = null |
| space_id | 否 | `(string \| null)` | default = null |
| mode | 否 | `"foundation" \| "deployment"` | default = "foundation" |
| auth_mode | 否 | `"iam_api_key" \| "bearer"` | default = "iam_api_key" |
| iam_url | 否 | `string` | default = "https://iam.cloud.ibm.com/identity/token" |

## `Workflow`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| name | 是 | `string` |  |
| description | 是 | `string` |  |
| source | 是 | [ResourceSource](#resourcesource) |  |
| enabled | 是 | `boolean` |  |
| current_version_id | 是 | [Id](#id) 或 `null` |  |
| node_types | 是 | `Array<"agent" \| "branch" \| "approval" \| "mcp_tool" \| "subgraph">` |  |
| template_document | 否 | [WorkflowDocument](#workflowdocument) |  |

## `WorkflowConversion`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | `"conversation" \| "yaml" \| "graph"` |  |
| target | 是 | `"yaml" \| "graph"` |  |
| session_id | 否 | [Id](#id) |  |
| through_message_id | 否 | [Id](#id) |  |
| yaml | 否 | `string` | minLength = 1 |
| document | 否 | [WorkflowDocument](#workflowdocument) |  |

## `WorkflowConversionJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"workflow_conversion"` |  |
| draft | 是 | [WorkflowConversionResult](#workflowconversionresult) |  |
| usage | 否 | [Usage](#usage) |  |

## `WorkflowConversionResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| document | 是 | [WorkflowDocument](#workflowdocument) 或 `null` |  |
| yaml | 是 | `(string \| null)` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |
| inferred_dependencies | 是 | `Array<string>` |  |
| requires_confirmation | 是 | `true` |  |

## `WorkflowCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 是 | `string` | minLength = 1 |
| description | 否 | `string` |  |
| write_scope | 是 | [WriteScope](#writescope) |  |
| document | 是 | [WorkflowDocument](#workflowdocument) |  |
| enabled | 否 | `boolean` | default = false |

## `WorkflowDocument`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"zeek.workflow/1"` |  |
| id | 是 | [Id](#id) |  |
| version | 是 | `string` | minLength = 1 |
| $defs | 否 | 映射值 [JsonSchemaDocument](#jsonschemadocument) |  |
| input_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| state_schema | 是 | [JsonSchemaDocument](#jsonschemadocument) |  |
| reducers | 否 | 映射值 [Reducer](#reducer) |  |
| nodes | 是 | 映射值 [WorkflowNode](#workflownode) |  |
| edges | 是 | [Edge](#edge) 数组 |  |
| loops | 否 | [Loop](#loop) 数组 |  |
| entry | 是 | `string` | minLength = 1 |
| output_bindings | 是 | 映射值 [Binding](#binding) |  |
| display | 否 | [JsonObject](#jsonobject) |  |
| initial_state | 否 | `{ [key: string]: unknown }` | 显式提供的初始用户状态。必须满足 state_schema，结构中的默认值不会自动生效。<br>default = {} |

## `WorkflowNode`

类型 [AgentNode](#agentnode) 或 [BranchNode](#branchnode) 或 [ApprovalNode](#approvalnode) 或 [McpToolNode](#mcptoolnode) 或 [SubgraphNode](#subgraphnode)

## `WorkflowNodeEvent`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| schema_version | 是 | `"1.0"` |  |
| event_id | 是 | [Id](#id) |  |
| sequence | 是 | `integer` | minimum = 1 |
| session_id | 是 | [Id](#id) |  |
| turn_id | 是 | [Id](#id) 或 `null` |  |
| run_id | 是 | [Id](#id) |  |
| job_id | 是 | [Id](#id) 或 `null` |  |
| generation | 是 | `integer` | minimum = 1 |
| invocation_id | 是 | [Id](#id) 或 `null` |  |
| attempt_id | 是 | [Id](#id) 或 `null` |  |
| timestamp | 是 | `string` | format = "date-time" |
| type | 是 | `"workflow.node"` |  |
| payload | 是 | [WorkflowNodeEventPayload](#workflownodeeventpayload) |  |

## `WorkflowNodeEventPayload`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workflow_version_id | 是 | [Id](#id) |  |
| graph_path | 是 | `Array<string>` |  |
| node_id | 是 | `string` | minLength = 1 |
| native_task_id | 是 | `string` | minLength = 1 |
| stage | 是 | `"execute" \| "complete"` |  |
| status | 是 | `"started" \| "completed" \| "waiting" \| "failed" \| "cancelled"` |  |

## `WorkflowPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Workflow](#workflow) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `WorkflowPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| name | 否 | `string` | minLength = 1 |
| description | 否 | `string` |  |
| enabled | 否 | `boolean` |  |

## `WorkflowRunCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| version_id | 是 | [Id](#id) |  |
| session_id | 是 | [Id](#id) |  |
| input | 是 | [JsonObject](#jsonobject) |  |
| debug | 否 | `boolean` | default = false |
| busy_action | 否 | `"reject" \| "queue"` | default = "queue" |

## `WorkflowSource`

类型 `({ "format": "json"; "document": Schemas["WorkflowDocument"] } \| { "format": "yaml"; "yaml": string })`

## `WorkflowValidation`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | [WorkflowSource](#workflowsource) |  |
| workspace_id | 否 | [Id](#id) 或 `null` |  |

## `WorkflowVersion`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| workflow_id | 是 | [Id](#id) |  |
| document | 是 | [WorkflowDocument](#workflowdocument) |  |
| document_digest | 是 | [Digest](#digest) |  |
| compiled_graph_digest | 是 | [Digest](#digest) |  |
| resource_digests | 是 | 映射值 [Digest](#digest) |  |
| compiler_version | 是 | `string` |  |

## `WorkflowVersionCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source | 是 | [WorkflowSource](#workflowsource) |  |

## `WorkflowVersionPage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [WorkflowVersion](#workflowversion) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `WorkingCopy`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| id | 是 | `string` | 不透明资源标识。<br>minLength = 1 |
| version | 是 | `integer` | minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| workspace_id | 是 | [Id](#id) |  |
| session_id | 是 | [Id](#id) |  |
| root_path | 是 | `string` |  |
| storage_mode | 否 | `"workspace"` | default = "workspace" |
| kind | 是 | `"worktree" \| "snapshot"` |  |
| base_snapshot_id | 是 | [Id](#id) |  |
| base_head | 否 | `(string \| null)` |  |
| status | 是 | `"preparing" \| "ready" \| "failed" \| "unavailable"` |  |
| job_id | 是 | [Id](#id) |  |
| captured_at | 是 | `(string \| null)` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |
| capture_job_id | 否 | `(string \| null)` | default = null |
| initial_snapshot_id | 否 | `(string \| null)` | default = null |

## `WorkingCopyJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 否 | `"working_copy"` | default = "working_copy" |
| working_copy_id | 是 | `string` | minLength = 1 |
| snapshot_id | 是 | `string` | minLength = 1 |
| root_path | 是 | `string` | minLength = 1 |

## `WorkingCopySettings`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| max_file_bytes | 否 | `integer` | default = 67108864 · minimum = 1 |
| max_files | 否 | `integer` | default = 100000 · minimum = 1 |
| max_total_bytes | 否 | `integer` | default = 2147483648 · minimum = 1 |
| prepare_timeout_seconds | 否 | `integer` | default = 300 · minimum = 1 |
| capture_attempts | 否 | `integer` | default = 3 · minimum = 1 |
| max_diff_bytes | 否 | `integer` | default = 1048576 · minimum = 1 |
| max_diff_lines | 否 | `integer` | default = 10000 · minimum = 1 |
| exclude | 否 | `Array<string>` |  |
| include | 否 | `Array<string>` |  |

## `Workspace`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| description | 否 | `string` | default = "" · maxLength = 2048 |
| aliases | 否 | `Array<string>` | maxItems = 32 |
| modified_at | 否 | `(string \| null)` |  |
| id | 是 | `string` | minLength = 1 |
| version | 否 | `integer` | default = 1 · minimum = 1 |
| created_at | 是 | `string` | format = "date-time" |
| updated_at | 是 | `string` | format = "date-time" |
| archived | 否 | `boolean` | default = false |
| deleted_at | 否 | `(string \| null)` | default = null |
| root_path | 是 | `string` |  |
| name | 是 | `string` |  |
| vcs_kind | 是 | `"git" \| "none"` |  |
| configuration_version | 否 | `integer` | default = 1 · minimum = 1 |
| execution_backends | 否 | `Array<"trusted_local" \| "isolated">` |  |
| diagnostics | 否 | [Diagnostic](#diagnostic) 数组 |  |

## `WorkspaceAvailability`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` | minLength = 1 |
| workspace_version | 是 | `integer` | minimum = 1 |
| root_path | 是 | `string` |  |
| status | 是 | `"available" \| "missing" \| "inaccessible" \| "changed" \| "unknown"` |  |
| checked_at | 是 | `string` | format = "date-time" |

## `WorkspaceConfigurationPatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| harness_mode | 否 | `"standard" \| "sim"` |  |
| model_ref | 否 | `(string \| null)` | default = null |
| execution_mode | 否 | `"trusted_local" \| "isolated"` |  |
| memory | 否 | [MemorySettings](#memorysettings) |  |
| search | 否 | [SearchSettings](#searchsettings) |  |
| context | 否 | [ContextSettings](#contextsettings) |  |
| reset_fields | 否 | `Array<string>` | 移除工作区覆盖项以继承用户设置，使用 memory.top_k 等路径。<br>maxItems = 32 |

## `WorkspaceCreate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| description | 否 | `string` | default = "" · maxLength = 2048 |
| aliases | 否 | `Array<string>` | maxItems = 32 |
| root_path | 是 | `string` | minLength = 1 |
| name | 否 | `string` | minLength = 1 |

## `WorkspaceExport`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| selection | 是 | `Array<"configuration" \| "sessions" \| "memories" \| "workflows" \| "skills" \| "agents">` | minItems = 1 · uniqueItems = true |

## `WorkspaceExportJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"workspace_export"` |  |
| artifact_id | 是 | [Id](#id) |  |

## `WorkspaceGitChanges`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| workspace_id | 是 | `string` |  |
| state | 是 | `"ready" \| "not_repository"` |  |
| branch | 否 | `(string \| null)` |  |
| head | 否 | `(string \| null)` |  |
| revision | 否 | `(string \| null)` |  |
| files | 否 | [GitChangedFile](#gitchangedfile) 数组 |  |
| total | 否 | `integer` | default = 0 · minimum = 0 |
| next_offset | 否 | `integer` 或 `null` |  |
| checked_at | 是 | `string` | format = "date-time" |

## `WorkspaceImport`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| source_ref | 是 | [SourceReference](#sourcereference) |  |
| selection | 是 | `Array<"configuration" \| "sessions" \| "memories" \| "workflows" \| "skills" \| "agents">` | minItems = 1 · uniqueItems = true |
| conflict_policy | 否 | `"reject" \| "rename"` | default = "reject" |

## `WorkspaceImportJobResult`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"workspace_import"` |  |
| workspace_id | 是 | [Id](#id) |  |
| imported_counts | 是 | `{ [key: string]: number }` |  |
| diagnostics | 是 | [Diagnostic](#diagnostic) 数组 |  |

## `WorkspacePage`

额外属性 `true` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| items | 是 | [Workspace](#workspace) 数组 |  |
| next_cursor | 是 | [Cursor](#cursor) 或 `null` |  |
| snapshot_cursor | 是 | [Cursor](#cursor) |  |

## `WorkspacePatch`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| description | 否 | `string` | maxLength = 2048 |
| aliases | 否 | `Array<string>` | maxItems = 32 |
| name | 否 | `string` | minLength = 1 |
| archived | 否 | `boolean` |  |

## `WorkspacePreview`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| kind | 是 | `"directory" \| "text" \| "image" \| "binary"` |  |
| entries | 否 | [WorkspacePreviewEntry](#workspacepreviewentry) 数组 |  |
| next_offset | 否 | `integer` 或 `null` |  |
| text | 否 | `(string \| null)` |  |
| page | 否 | [ChangeTextPage](#changetextpage) 或 `null` |  |
| media_type | 否 | `(string \| null)` |  |
| content_base64 | 否 | `(string \| null)` |  |
| byte_length | 否 | `integer` | default = 0 |
| truncated | 否 | `boolean` | default = false |

## `WorkspacePreviewEntry`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| path | 是 | `string` |  |
| kind | 是 | `"directory" \| "file"` |  |

## `WorkspaceReassociate`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| root_path | 是 | `string` | minLength = 1 |

## `WorkspaceRegistrationJobResult`

额外属性 `false` · 条件 无

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| kind | 是 | `"workspace_registration"` |  |
| outcome | 是 | `"registered" \| "created" \| "reused"` |  |
| root_path | 是 | `string` | minLength = 1 |
| workspace_id | 是 | [Id](#id) |  |
| source_input_id | 是 | [Id](#id) |  |

## `WriteScope`

额外属性 `false` · 条件 allOf

| 字段 | 必填 | 类型 | 说明与约束 |
|---|---|---|---|
| scope | 是 | `"user" \| "workspace"` |  |
| workspace_id | 否 | [Id](#id) 或 `null` |  |

</details>

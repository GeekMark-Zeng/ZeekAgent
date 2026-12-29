---
status: current
reviewed: 2026-12-29
---

# Fields · 546 models

[简体中文](api-models.zh-CN.md) · [API guide](api-reference.md) · [Operations](operations.md) · [OpenAPI 1.0.0-rc.188](../../../contracts/api/openapi/openapi.json)

Expand a letter and follow linked types to related fields. See OpenAPI for full constraints.

[A](#group-a) · [B](#group-b) · [C](#group-c) · [D](#group-d) · [E](#group-e) · [F](#group-f) · [G](#group-g) · [H](#group-h) · [I](#group-i) · [J](#group-j) · [K](#group-k) · [L](#group-l) · [M](#group-m) · [N](#group-n) · [O](#group-o) · [P](#group-p) · [R](#group-r) · [S](#group-s) · [T](#group-t) · [U](#group-u) · [V](#group-v) · [W](#group-w)

<a id="group-a"></a>

<details>
<summary>A · 39</summary>

## `AbsoOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| fast_model | yes | `string` | minLength = 1 |
| slow_model | yes | `string` | minLength = 1 |

## `AcceptanceEvidence`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| coverage_id | no | `("input_types" \| "entity_identity" \| "relationship_integrity" \| "accepted_transition" \| "failure_recovery" \| "saved_backup_recovery" \| "independent_composition" \| null)` | default = null |
| scenario | no | [BehaviorScenario](#behaviorscenario) or `null` | default = null |
| evidence_kind | no | `"execution" \| "inspection"` | Use inspection only for source/documentation observations. Required behavioral outcomes need execution. An explicitly permitted inapplicable coverage dimension needs concrete inspected source paths and an explanation, never a nominal passing test.<br>default = "execution" |
| criterion_id | no | `(string \| null)` | Copy the service-issued Goal criterion identity and preserve its original requirement.<br>default = null |
| failure_origin | no | `("product" \| "test_harness" \| null)` | For a failed item only: product means required behavior is defective; test_harness means observed fixture, selector or probe code is wrong and has not established a product defect. Explain the concrete diagnosis in evidence. Unknown origins retain conservative source-repair routing. This never grants a pass or waives the requirement; corrected evidence must still be independently assessed.<br>default = null |
| obligation_id | no | `(string \| null)` | Copy the service-supplied regression obligation ID when accounting for an existing test change. Explain removed/disabled behavior and the current replacement assertions in evidence; cite their test paths and matching executed receipts.<br>default = null |
| requirement | yes | `string` | minLength = 1 · maxLength = 2048 |
| status | yes | `"passed" \| "failed" \| "blocked"` |  |
| evidence | yes | `string` | minLength = 1 · maxLength = 4096 |
| dependency_paths | yes | `Array<string>` | maxItems = 256 |
| process_ids | no | `Array<string>` | maxItems = 64 |

## `Agent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| definition | yes | [AgentDefinition](#agentdefinition) |  |
| source | yes | [ResourceSource](#resourcesource) |  |
| enabled | yes | `boolean` |  |
| effective_tools | yes | `Array<string>` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `AgentCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| definition | yes | [AgentDefinition](#agentdefinition) |  |
| write_scope | yes | [WriteScope](#writescope) |  |
| enabled | no | `boolean` | default = true |

## `AgentDefinition`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | yes | `string` | minLength = 1 |
| type | yes | `"main" \| "sub"` |  |
| description | no | `string` | default = "" |
| extends | no | `"builtin"` |  |
| system_prompt | no | `string` | default = "" |
| model_ref | no | `(string \| null)` | default = null |
| tools | no | `Array<string>` | uniqueItems = true |
| skills | no | `Array<string>` | uniqueItems = true |
| delegation | no | [DelegationPolicy](#delegationpolicy) |  |
| permission | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "workspace_full" |

## `AgentNode`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| type | yes | `"agent"` |  |
| input_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | yes | Map to [Binding](#binding) |  |
| permission | no | [Permission](#permission) |  |
| timeout_seconds | no | `integer` | minimum = 1 |
| on_error | no | [ErrorPolicy](#errorpolicy) |  |
| state_writes | no | [JsonObject](#jsonobject) |  |
| agent_ref | yes | `string` | minLength = 1 |
| model_ref | yes | `(string \| null)` |  |
| tools | yes | `Array<string>` |  |
| prompt | no | `string` |  |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |
| write_scope | no | [AgentWriteScope](#agentwritescope) |  |

## `AgentPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Agent](#agent) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `AgentPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| definition | no | [AgentDefinition](#agentdefinition) |  |
| enabled | no | `boolean` |  |

## `AgentTask`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| development_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` |  |
| logical_key | yes | `string` |  |
| managed_by | no | `"coordinator" \| "verification"` | default = "coordinator" |
| contract | yes | [AgentTaskContract](#agenttaskcontract) |  |
| admission_digest | no | `(string \| null)` | default = null |
| execution_binding | no | `({ [key: string]: unknown } \| null)` | default = null |
| command_check | no | `({ [key: string]: unknown } \| null)` | default = null |
| status | no | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` | default = "queued" |
| revision | no | `integer` | default = 1 |
| execution_epoch | no | `integer` | default = 0 |
| baseline_snapshot_id | no | `(string \| null)` | default = null |
| invocation_id | no | `(string \| null)` | default = null |
| message | no | `string` | default = "" |
| result | no | `{ [key: string]: unknown }` |  |
| module_inputs | no | `{ [key: string]: unknown }` |  |
| verification_strategy | no | `("standard" \| "goal" \| null)` | Service-frozen verification depth at admission; not task-granted authority.<br>default = null |

## `AgentTaskCancel`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_revision | yes | `integer` | minimum = 1 |
| expected_generation | yes | `integer` | minimum = 1 |

## `AgentTaskContract`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| title | yes | `string` | minLength = 1 · maxLength = 160 |
| purpose | yes | `"analysis" \| "implementation" \| "verification"` |  |
| template_ref | no | `(string \| null)` | default = null |
| requested_capabilities | no | `(Array<"file_read" \| "file_edit" \| "validation" \| "web_read" \| "artifact_read" \| "skill_read"> \| null)` | default = null |
| task | yes | `string` | minLength = 1 · maxLength = 32768 |
| context | no | `string` | default = "" · maxLength = 32768 |
| acceptance_criteria | yes | `Array<string>` | minItems = 1 · maxItems = 64 |
| non_goals | no | `Array<string>` | maxItems = 64 |
| writable_paths | no | `Array<string>` | maxItems = 256 |
| owner_key | no | `(string \| null)` | default = null |
| depends_on | no | `Array<string>` | maxItems = 64 |
| input_artifact_ids | no | `Array<string>` | Explicit immutable artifact inputs admitted from the parent scope. An ID in prose grants no access.<br>maxItems = 4096 |
| images | no | [InputImageBlock](#inputimageblock) array | maxItems = 16 |
| role_brief | no | `string` | Task guidance only. It cannot grant authority or change policy.<br>default = "" · maxLength = 4096 |
| read_paths | no | [FileScopeTarget](#filescopetarget) array or `null` | Restrict the fixed input view. Omit to inherit it; [] grants no file reads.<br>default = null |

## `AgentTaskMessage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| task_id | yes | `string` |  |
| sequence | yes | `integer` |  |
| sender | yes | `"user" \| "coordinator"` |  |
| kind | yes | `"clarification" \| "context" \| "guidance"` |  |
| content | yes | `string` |  |
| created_at | yes | `string` |  |
| delivered | no | `boolean` | default = false |

## `AgentTaskMessageCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_revision | yes | `integer` | minimum = 1 |
| expected_generation | yes | `integer` | minimum = 1 |
| client_message_id | yes | `string` | minLength = 1 · maxLength = 200 |
| kind | no | `"clarification" \| "context" \| "guidance"` | default = "context" |
| content | yes | `string` | minLength = 1 · maxLength = 32768 |

## `AgentTaskMessagePage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [AgentTaskMessage](#agenttaskmessage) array |  |
| cursor | no | `integer` | default = 0 |
| next_cursor | no | `integer` or `null` | default = null |

## `AgentTaskPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [AgentTaskSummary](#agenttasksummary) array |  |

## `AgentTaskSummary`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| development_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` |  |
| logical_key | yes | `string` |  |
| managed_by | no | `"coordinator" \| "verification"` | default = "coordinator" |
| contract | yes | [AgentTaskContract](#agenttaskcontract) |  |
| admission_digest | no | `(string \| null)` | default = null |
| execution_binding | no | `({ [key: string]: unknown } \| null)` | default = null |
| command_check | no | `({ [key: string]: unknown } \| null)` | default = null |
| status | no | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` | default = "queued" |
| revision | no | `integer` | default = 1 |
| execution_epoch | no | `integer` | default = 0 |
| baseline_snapshot_id | no | `(string \| null)` | default = null |
| invocation_id | no | `(string \| null)` | default = null |
| message | no | `string` | default = "" |
| result | no | `{ [key: string]: unknown }` |  |
| module_inputs | no | `{ [key: string]: unknown }` |  |
| pending_message_count | no | `integer` | default = 0 |
| message_cursor | no | `integer` | default = 0 |
| verification_strategy | no | `("standard" \| "goal" \| null)` | Service-frozen verification depth at admission; not task-granted authority.<br>default = null |

## `AgentWriteScope`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| allow | yes | [FileScopeAllow](#filescopeallow) array | maxItems = 256 |
| deny | yes | [FileScopeTarget](#filescopetarget) array | maxItems = 256 |

## `Approval`

Additional properties `true` · Conditions oneOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| continuation_job_id | no | `(string \| null)` | Durable job that verifies the original checkpoint before admitting continuation. |
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| operation_id | yes | [Id](#id) |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | no | `integer` or `null` |  |
| interrupt_ref | no | `(string \| null)` |  |
| request_version | yes | `integer` | minimum = 1 |
| action_digest | yes | [Digest](#digest) |  |
| normalized_action | yes | [JsonObject](#jsonobject) |  |
| target | yes | [JsonObject](#jsonobject) |  |
| high_risk | yes | `boolean` |  |
| allowed_decisions | yes | `Array<"approve" \| "reject" \| "edit">` |  |
| allowed_grant_scopes | yes | `Array<"none" \| "session" \| "workspace" \| "user">` |  |
| status | yes | `"pending" \| "approved" \| "rejected" \| "superseded" \| "expired"` |  |
| expires_at | yes | `(string \| null)` |  |
| editable_tool_name | no | `string` or `null` | The fixed tool name; editing cannot select another tool. |
| editable_args | no | `{ [key: string]: unknown } \| null` | Complete editable arguments, available only when edit is offered. |
| argument_schema | no | `{ [key: string]: unknown } \| null` | Frozen JSON Schema for edited_args. Runtime validation and permission checks still apply. |
| edited_from_approval_id | no | `string` or `null` | The previous approval in this edit chain. |

## `ApprovalContinuationJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | no | `"approval_continuation"` | default = "approval_continuation" |
| run_id | yes | `string` | minLength = 1 |
| generation | yes | `integer` | minimum = 1 |
| checkpoint_id | yes | `string` | minLength = 1 |
| approval_id | yes | `string` | minLength = 1 |
| approval_version | yes | `integer` | minimum = 1 |

## `ApprovalDecision`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_version | yes | `integer` | minimum = 1 |
| decision | yes | `"approve" \| "reject" \| "edit"` |  |
| action_digest | yes | [Digest](#digest) |  |
| edited_args | no | [JsonObject](#jsonobject) or `null` |  |
| grant_scope | no | `"none" \| "session" \| "workspace" \| "user"` | default = "none" |

## `ApprovalDecisionResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| approval | yes | [Approval](#approval) |  |
| grant_id | yes | [Id](#id) or `null` |  |
| new_approval_id | yes | [Id](#id) or `null` |  |
| resume_queued | yes | `boolean` |  |

## `ApprovalEvent`

Additional properties `true` · Conditions oneOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"approval.request" \| "approval.resolved"` |  |
| payload | yes | [ApprovalEventPayload](#approvaleventpayload) |  |

## `ApprovalEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| approval_id | yes | [Id](#id) |  |
| request_version | yes | `integer` | minimum = 1 |
| operation_id | yes | [Id](#id) |  |
| action_digest | yes | [Digest](#digest) |  |
| status | yes | `"pending" \| "approved" \| "rejected" \| "superseded" \| "expired"` |  |

## `ApprovalNode`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| type | yes | `"approval"` |  |
| input_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | yes | Map to [Binding](#binding) |  |
| permission | no | [Permission](#permission) |  |
| timeout_seconds | no | `integer` | minimum = 1 |
| on_error | no | [ErrorPolicy](#errorpolicy) |  |
| state_writes | no | [JsonObject](#jsonobject) |  |
| prompt | yes | `string` | minLength = 1 |
| decision_field | yes | `string` | minLength = 1 |
| on_reject | no | `"terminate" \| "pause"` | default = "terminate" |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |

## `ApprovalPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Approval](#approval) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `Artifact`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| digest | yes | [Digest](#digest) |  |
| media_type | yes | `string` |  |
| byte_length | yes | `integer` | minimum = 0 |
| filename | no | `(string \| null)` |  |
| status | yes | `"preparing" \| "ready" \| "unavailable"` |  |
| content_url | yes | `string` | format = "uri-reference" |
| origin | yes | [JsonObject](#jsonobject) | External file artifacts identify operation_id, run_id and file_stage=before/after. Canonical artifacts published from uploaded evidence also identify reconciled_from. Snapshot artifacts identify snapshot_id and run_id. New records also include snapshot_role as manifest or file; this optional metadata does not alter immutable content digests. |

## `ArtifactEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"artifact.created"` |  |
| payload | yes | [ArtifactEventPayload](#artifacteventpayload) |  |

## `ArtifactEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| artifact_id | yes | [Id](#id) |  |
| digest | yes | [Digest](#digest) |  |
| media_type | yes | `string` |  |
| byte_length | yes | `integer` | minimum = 0 |

## `ArtifactPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Artifact](#artifact) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `ArtifactRef`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| artifact_id | yes | [Id](#id) |  |
| digest | no | [Digest](#digest) or `null` |  |
| media_type | no | `string` |  |
| byte_length | no | `integer` | minimum = 0 |

## `ArtifactUpload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| file | yes | `string` | format = "binary" |
| purpose | no | `"message" \| "import" \| "evidence"` | default = "message" |
| session_id | no | [Id](#id) |  |
| filename | no | `string` |  |

## `AssertionReference`

Additional properties `false` · Conditions anyOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| process_id | yes | `string` | minLength = 1 · maxLength = 256 |
| browser_step | no | `integer` or `null` | Zero-based index in the recorded run_browser calls array, pointing to an actual browser_verify_* assertion, not evaluate, snapshot or screenshot. Reuse a valid existing step; a new execution is not required just to label old evidence.<br>default = null |
| test_path | no | `(string \| null)` | For a command receipt, the executed test source within its input snapshot.<br>default = null |
| test_name | no | `(string \| null)` | Exact test or assertion name in that source; inspect actual execution output to confirm it ran. A command exit code alone does not establish this assertion.<br>default = null |

## `Attempt`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| output_performance | no | [ModelOutputPerformance](#modeloutputperformance) or `null` | Final local model timing and output measurement; null when not observed. |
| model_ref | no | `(string \| null)` | Configured model used by this attempt; null for non-model attempts or unavailable model metadata. |
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| run_id | yes | [Id](#id) |  |
| invocation_id | no | [Id](#id) or `null` |  |
| parent_attempt_id | no | [Id](#id) or `null` |  |
| kind | yes | `"graph" \| "model" \| "tool"` |  |
| attempt_number | yes | `integer` | minimum = 1 |
| status | yes | `"running" \| "succeeded" \| "failed" \| "cancelled"` |  |
| error | no | [Diagnostic](#diagnostic) or `null` |  |

## `AttemptEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"attempt.started" \| "attempt.finished"` |  |
| payload | yes | [AttemptEventPayload](#attempteventpayload) |  |

## `AttemptEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| model_ref | no | `(string \| null)` | Configured model used by this attempt; null for non-model attempts or unavailable model metadata. |
| attempt_id | yes | [Id](#id) |  |
| kind | yes | `"graph" \| "model" \| "tool"` |  |
| attempt_number | yes | `integer` | minimum = 1 |
| status | yes | `"running" \| "succeeded" \| "failed" \| "cancelled"` |  |
| supersedes_attempt_id | no | [Id](#id) or `null` |  |

## `AttemptPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Attempt](#attempt) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `Authorization`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| server_id | yes | [Id](#id) |  |
| status | yes | `"pending" \| "authorized" \| "denied" \| "failed" \| "expired"` |  |
| authorization_url | yes | `(string \| null)` |  |
| expires_at | yes | `string` | format = "date-time" |
| credential_ref | yes | [Id](#id) or `null` |  |
| callback_url | yes | `string` | Stable loopback callback URL for this server; the single-use state identifies the transaction.<br>format = "uri" |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `AuthorizationCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| scopes | no | `Array<string>` | maxItems = 100 |
| session_id | no | [Id](#id) or `null` |  |

## `AzureOpenAIOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| api_version | yes | `string` | pattern = "^\\d{4}-\\d{2}-\\d{2}(?:-preview)?$" |

</details>

<a id="group-b"></a>

<details>
<summary>B · 10</summary>

## `BedrockOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| region | yes | `string` | pattern = "^[a-z]{2}(?:-[a-z0-9]+)+-\\d+$" |
| base_model_id | no | `(string \| null)` | Optional known foundation model for opaque inference profile IDs; no lookup is performed.<br>default = null |

## `BehaviorScenario`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| given | yes | `string` | Concrete input and prior state, including boundary values.<br>minLength = 1 · maxLength = 2048 |
| when | yes | `string` | Actual entry point and ordered downstream actions exercised.<br>minLength = 1 · maxLength = 2048 |
| then | yes | `string` | Expected observable result, derived from the requirement.<br>minLength = 1 · maxLength = 2048 |
| observed | yes | `string` | Actual values and outcome from the cited execution.<br>minLength = 1 · maxLength = 2048 |
| oracle | yes | `string` | Why the expected result follows from the public contract or business invariant; do not derive the expected value by calling the implementation being checked.<br>minLength = 1 · maxLength = 2048 |
| assertions | yes | [AssertionReference](#assertionreference) array | minItems = 1 · maxItems = 32 |

## `Binding`

Type `({ "from": string } \| { "value": Schemas["JsonValue"] })`

## `BranchNode`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| type | yes | `"branch"` |  |
| input_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | no | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | yes | Map to [Binding](#binding) |  |
| permission | no | [Permission](#permission) |  |
| timeout_seconds | no | `integer` | minimum = 1 |
| on_error | no | [ErrorPolicy](#errorpolicy) |  |
| state_writes | no | [JsonObject](#jsonobject) |  |
| rules | yes | `Array<{ "when": Schemas["JsonObject"]; "to": string }>` | minItems = 1 |
| default_to | yes | `string` | minLength = 1 |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |

## `Breakpoint`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| graph_path | yes | `Array<string>` |  |
| node_id | yes | `string` | minLength = 1 |
| when | yes | `"before" \| "after"` |  |

## `BreakpointSet`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| version | yes | `integer` | minimum = 1 |
| breakpoints | yes | [Breakpoint](#breakpoint) array |  |

## `BreakpointsUpdate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| breakpoints | yes | [Breakpoint](#breakpoint) array |  |

## `BrowserReportReference`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| run_id | yes | `string` | minLength = 1 |
| generation | yes | `integer` | minimum = 1 |
| process_id | yes | `string` | minLength = 1 |
| report_artifact_id | yes | `string` | minLength = 1 |

## `BrowserScreenshot`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| step | yes | `integer` | minimum = 0 |
| artifact_id | yes | `string` | minLength = 1 |
| digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| filename | yes | `string` | minLength = 1 |
| media_type | yes | `"image/png" \| "image/jpeg"` |  |

## `BrowserScreenshots`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [BrowserScreenshot](#browserscreenshot) array |  |

</details>

<a id="group-c"></a>

<details>
<summary>C · 51</summary>

## `Capabilities`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| api_version | yes | `"v1"` |  |
| openapi_version | no | `"3.1.0"` |  |
| workflow_node_types | yes | `Array<"agent" \| "branch" \| "approval" \| "mcp_tool" \| "subgraph">` |  |
| execution_backends | yes | [ExecutionMode](#executionmode) array |  |
| pty | yes | `false` |  |
| client_authentication | yes | `"none"` |  |
| limits | yes | [Limits](#limits) |  |
| diagnostics | no | [Diagnostic](#diagnostic) array |  |
| implemented_operations | no | `Array<string>` | Operation identifiers implemented by this service build; backend availability remains separate. |

## `CatalogItem`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | [Id](#id) |  |
| name | yes | `string` |  |
| description | yes | `string` |  |
| qualified_name | no | `string` |  |
| available | yes | `boolean` |  |
| source | no | [ResourceSource](#resourcesource) |  |
| diagnostics | no | [Diagnostic](#diagnostic) array | Diagnostics for this discovered catalog item.<br>default = [] |

## `CatalogPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [CatalogItem](#catalogitem) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `ChangeFile`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | minLength = 1 |
| path | yes | `string` |  |
| old_path | no | `(string \| null)` | default = null |
| kind | yes | `"add" \| "modify" \| "delete" \| "rename" \| "binary"` |  |
| before_hash | yes | `(string \| null)` |  |
| after_hash | yes | `(string \| null)` |  |
| binary | no | `boolean` | default = false |
| before_state | yes | [FileState](#filestate) or `null` |  |
| after_state | yes | [FileState](#filestate) or `null` |  |
| dependency_file_ids | no | `Array<string>` |  |
| diff_artifact_id | no | `(string \| null)` | default = null |
| before_artifact_id | no | `(string \| null)` | default = null |
| after_artifact_id | no | `(string \| null)` | default = null |
| diff_omitted_reason | no | `("binary" \| "size_limit" \| "line_limit" \| "metadata_only" \| null)` | default = null |

## `ChangeFilePage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [ChangeFile](#changefile) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `ChangeSet`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | minLength = 1 |
| version | no | `integer` | default = 1 · minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| working_copy_id | yes | `string` |  |
| base_snapshot_id | yes | `string` |  |
| proposal_snapshot_id | yes | `string` |  |
| digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| status | yes | `"ready"` |  |
| file_count | yes | `integer` | minimum = 0 |

## `ChangeSetCreate`

Default to the current rolling baseline. refresh_target_base explicitly captures the original directory as a new baseline without writing project files; it cannot be combined with base_snapshot_id.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| base_snapshot_id | no | `(string \| null)` | default = null |
| refresh_target_base | no | `boolean` | default = false |

## `ChangeSetEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"changeset.changed"` |  |
| payload | yes | [ChangeSetEventPayload](#changeseteventpayload) |  |

## `ChangeSetEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| changeset_id | yes | [Id](#id) |  |
| version | yes | `integer` | minimum = 1 |
| digest | yes | [Digest](#digest) |  |
| status | yes | `string` |  |

## `ChangeSetJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"changeset"` | default = "changeset" |
| changeset_id | yes | `string` | minLength = 1 |

## `ChangeSetPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [ChangeSet](#changeset) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `ChangeTextPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| document_id | yes | `string` |  |
| view | yes | `"diff" \| "full" \| "before" \| "after"` |  |
| offset | yes | `integer` | minimum = 0 |
| total_rows | yes | `integer` | minimum = 0 |
| page_size | yes | `integer` | minimum = 0 |
| rows | yes | [ChangeTextRow](#changetextrow) array |  |
| comparison_status | yes | `"ready" \| "pending" \| "unavailable"` |  |
| change_spans | no | `(Array<Array<number>> \| null)` | Optional first-page change index. Each entry contains the zero-based display offset, removed rows, added rows, removed source lines and added source lines.<br>default = null |

## `ChangeTextRow`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| number | yes | `integer` or `null` |  |
| content | yes | `string` |  |
| kind | yes | `"normal" \| "added" \| "removed" \| "context"` |  |
| continuation | no | `boolean` | default = false |
| no_newline | no | `boolean` | default = false |

## `Checkpoint`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| checkpoint_ref | yes | [CheckpointRef](#checkpointref) |  |
| recoverable | yes | `boolean` |  |
| reason | no | `(string \| null)` |  |
| superstep | yes | `integer` | minimum = 0 |
| protected_by | yes | [Id](#id) array | Retaining resource IDs or reserved retention:<reason> markers. |
| source_run_id | yes | [Id](#id) |  |
| generation | yes | `integer` | minimum = 1 |
| saved_at | no | `(string \| null)` | Time at which this checkpoint was written. |
| turn_number | no | `integer` or `null` |  |
| task_excerpt | no | `(string \| null)` | Bounded excerpt of the originating user turn in this session. |
| position | no | `("context" \| "intent" \| "implementation" \| "coordination" \| "verification" \| "repair" \| "prepare_response" \| "response" \| "conclusion" \| "complete" \| "workflow" \| null)` | Recorded position of the saved execution. |
| evidence_round | no | `integer` or `null` |  |
| outcome_counts | no | `{ [key: string]: number }` | Item verdicts recorded in required reviews at this checkpoint. |
| changed_paths | no | `Array<string>` | Up to four workspace-relative paths recorded by verification.<br>maxItems = 4 |
| changed_path_count | no | `integer` | minimum = 0 |
| recorded_nodes | no | `Array<string>` | Up to four node names with a recorded workflow result, excluding their inputs and outputs.<br>maxItems = 4 |
| recorded_node_count | no | `integer` | Number of distinct workflow nodes with a result at this checkpoint.<br>minimum = 0 |

## `CheckpointCriterion`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| check | yes | `string` |  |
| requirement | yes | `(string \| null)` |  |
| evidence | yes | `(string \| null)` |  |
| reasons | no | `Array<string>` | Optional descriptions of recorded verification issues. Never inferred from the author's evidence. |

## `CheckpointDetails`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| session_id | yes | `string` |  |
| source_run_id | yes | `string` |  |
| checkpoint_id | yes | `string` |  |
| section | yes | `"paths" \| "passed" \| "blocked" \| "failed"` |  |
| total | yes | `integer` | minimum = 0 |
| next_offset | yes | `integer` or `null` |  |
| paths | yes | `Array<string>` |  |
| items | yes | [CheckpointCriterion](#checkpointcriterion) array |  |

## `CheckpointEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"checkpoint.confirmed"` |  |
| payload | yes | [CheckpointEventPayload](#checkpointeventpayload) |  |

## `CheckpointEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| checkpoint_ref | yes | [CheckpointRef](#checkpointref) |  |
| superstep | yes | `integer` | minimum = 0 |

## `CheckpointPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Checkpoint](#checkpoint) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `CheckpointRef`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| thread_id | yes | [Id](#id) |  |
| checkpoint_ns | yes | `string` |  |
| checkpoint_id | yes | [Id](#id) |  |
| graph_version | yes | `string` |  |
| config_digest | yes | [Digest](#digest) |  |

## `CloudflareOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| account_id | yes | `string` | pattern = "^[a-f0-9]{32}$" |

## `CloudIdentityOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| mode | yes | `"azure_cli" \| "azure_client_secret" \| "azure_managed_identity" \| "google_adc" \| "google_service_account" \| "aws_profile" \| "aws_keys" \| "databricks_profile" \| "databricks_oauth"` |  |
| sdk_runtime_ref | no | `(string \| null)` | default = null |
| tenant_id | no | `(string \| null)` | default = null |
| client_id | no | `(string \| null)` | default = null |
| profile | no | `(string \| null)` | default = null |
| config_path | no | `(string \| null)` | default = null |
| credentials_path | no | `(string \| null)` | default = null |
| scope | no | `(string \| null)` | default = null |
| authority | no | `(string \| null)` | default = null |

## `Command`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | yes | `string` |  |
| description | yes | `string` |  |
| argument_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| available | yes | `boolean` |  |

## `CommandExecute`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | yes | `"model" \| "tree" \| "fork" \| "export" \| "clear" \| "help" \| "agents" \| "skills" \| "mcp" \| "permissions" \| "goal"` |  |
| args | yes | [JsonObject](#jsonobject) |  |
| session_id | no | [Id](#id) or `null` |  |
| expected_version | no | `integer` | minimum = 1 |

## `CommandInput`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| input_paths | no | `Array<string>` | Required workspace-relative files or directories in the command snapshot. Use '.' for integrated checks. This declares dependencies, never extra permissions.<br>maxItems = 256 |
| command | no | `(string \| null)` | default = null |
| program | no | `(string \| null)` | default = null |
| argv | no | `Array<string>` | maxItems = 256 |
| cwd | no | `string` | default = "." · minLength = 1 · maxLength = 4096 |
| shell | no | `"default" \| "powershell" \| "cmd" \| "bash" \| "sh"` | default = "default" |
| timeout_seconds | no | `integer` or `null` | default = null |

## `CommandPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Command](#command) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `CommandResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"data" \| "run" \| "job" \| "preview"` |  |
| data | yes | [JsonValue](#jsonvalue) |  |
| resource_url | yes | `(string \| null)` |  |

## `CompressionPreview`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| preview_id | yes | [Id](#id) |  |
| context_version | yes | `integer` | minimum = 1 |
| source_message_ids | yes | [Id](#id) array |  |
| summary | yes | `string` |  |
| tokens_before | yes | `integer` | minimum = 0 |
| tokens_after | yes | `integer` | minimum = 0 |
| usage | no | [Usage](#usage) |  |
| expires_at | yes | `string` | format = "date-time" |

## `CompressionResult`

Type `({ "action": "preview"; "preview": Schemas["CompressionPreview"]; [key: string]: unknown } \| { "action": "apply"; "context": Schemas["Context"]; "effective_at"?: "next_turn" \| "next_model_call"; [key: string]: unknown })`

## `ConfigurationEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"configuration.changed"` |  |
| payload | yes | [ConfigurationEventPayload](#configurationeventpayload) |  |

## `ConfigurationEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_ids | no | [Id](#id) array | Workspaces checked together when resource_kind is workspace_profile_checks.<br>minItems = 1 · maxItems = 200 · uniqueItems = true |
| resource_id | yes | [Id](#id) |  |
| resource_kind | yes | `string` |  |
| version | yes | `integer` | minimum = 1 |
| config_digest | yes | [Digest](#digest) |  |

## `ContentBlock`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| type | yes | `"text" \| "image" \| "reasoning" \| "tool_call" \| "tool_result" \| "artifact"` |  |
| block_id | no | [Id](#id) |  |
| text | no | `(string \| null)` |  |
| artifact_id | no | [Id](#id) or `null` |  |
| tool_call_id | no | [Id](#id) or `null` |  |
| tool_name | no | `(string \| null)` |  |
| data | no | [JsonValue](#jsonvalue) |  |

## `Context`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| session_id | yes | [Id](#id) |  |
| invocation_id | no | [Id](#id) or `null` |  |
| context_epoch | yes | `integer` | minimum = 0 |
| model_ref | no | `(string \| null)` |  |
| message_ids | yes | [Id](#id) array |  |
| memory_ids | yes | [Id](#id) array |  |
| skill_names | yes | `Array<string>` |  |
| usage | yes | [Usage](#usage) |  |
| max_input_tokens | yes | `integer` or `null` | Effective input allowance for this actual call, after reserving output for shared-window profiles. |
| context_window_tokens | no | `integer` or `null` | Shared context window for this actual call; null when model capacity is unavailable. |
| max_output_tokens | no | `integer` or `null` | Output limit used by this actual call, including reduced summary or intent limits. |
| reasoning_effort | no | `(string \| null)` | Requested effort for this actual call. Null means provider default or an older record; it does not report an unobserved provider decision.<br>default = null |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |
| attempt_id | no | [Id](#id) or `null` |  |
| input_digest | no | [Digest](#digest) |  |
| message_sources | no | [ContextSource](#contextsource) array |  |
| agent_sources | no | [ContextSource](#contextsource) array | Frozen agent and inherited builtin source versions used in the model input. |
| memory_sources | no | [ContextSource](#contextsource) array |  |
| skill_sources | no | [ContextSource](#contextsource) array | Frozen skill resource versions actually injected into this model input.<br>default = [] |
| instruction_sources | no | [ContextSource](#contextsource) array | Immutable artifacts containing applicable AGENTS.md instructions actually used.<br>default = [] |
| estimated_input_tokens | no | `integer` or `null` | Native message token estimate, separate from provider-reported usage. |
| checkpoint_sources | no | [CheckpointRef](#checkpointref) array | default = [] |
| kind | no | `"observed" \| "projection"` | Actual model input or an explicit future projection returned by a control mutation. Read APIs return observed records only.<br>default = "observed" |

## `ContextClear`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_context_version | yes | `integer` | minimum = 1 |

## `ContextClearResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| context | yes | [Context](#context) |  |
| effective_at | yes | `"now" \| "next_turn"` |  |
| source_context_id | yes | [Id](#id) |  |

## `ContextCompression`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| action | yes | `"preview" \| "apply"` |  |
| expected_context_version | yes | `integer` | minimum = 1 |
| preview_id | no | [Id](#id) |  |

## `ContextEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"context.changed" \| "context.compressed"` |  |
| payload | yes | [ContextEventPayload](#contexteventpayload) |  |

## `ContextEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| context_id | yes | [Id](#id) |  |
| version | yes | `integer` | minimum = 1 |
| source_message_ids | no | [Id](#id) array |  |
| tokens_before | no | `integer` or `null` |  |
| tokens_after | no | `integer` or `null` |  |

## `ContextHistoryPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Context](#context) array |  |
| next_version | yes | `integer` | minimum = 0 |
| has_more | yes | `boolean` |  |

## `ContextSettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| automatic_compression | no | `boolean` | default = true |
| summary_model_ref | no | `(string \| null)` | default = null |
| tool_preview_chars | no | `integer` | default = 2000 · minimum = 1 |
| preview_ttl_seconds | no | `integer` | default = 1800 · minimum = 1 |

## `ContextSource`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | [Id](#id) |  |
| version | yes | `integer` | minimum = 1 |
| digest | yes | [Digest](#digest) |  |

## `CoordinationMemory`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | minLength = 1 |
| version | no | `integer` | default = 1 · minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| scope | no | `"user"` | default = "user" |
| scope_id | yes | `string` | minLength = 1 |
| content | yes | `string` |  |
| category | yes | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| confidence | yes | `number` | minimum = 0 · maximum = 1 |
| source_ids | yes | `Array<string>` |  |
| source_digest | no | `(string \| null)` |  |
| never_forget | yes | `boolean` |  |
| status | yes | `"active" \| "superseded" \| "expired"` |  |
| supersedes | no | `(string \| null)` |  |
| basis | yes | [CoordinationMemoryBasis](#coordinationmemorybasis) |  |
| source_available | no | `boolean` | default = true |

## `CoordinationMemoryBasis`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength = 1 |
| input_id | yes | `string` | minLength = 1 |
| input_revision | yes | `integer` | minimum = 1 |
| input_digest | yes | `string` | minLength = 1 |
| start_offset | yes | `integer` | minimum = 0 |
| end_offset | yes | `integer` | minimum = 1 |
| strength | yes | `"user_statement" \| "user_correction" \| "inferred_experience" \| "confirmed_experience"` |  |
| policy_revision | no | `integer` or `null` |  |
| report | no | [HyperReportReference](#hyperreportreference) or `null` |  |

## `CoordinationMemoryPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 |
| items | yes | [CoordinationMemory](#coordinationmemory) array |  |
| next_cursor | no | `(string \| null)` |  |

## `CoordinationMemoryReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| supersedes | no | `(string \| null)` |  |

## `CoordinationMemoryRevision`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 |
| content | yes | `string` | minLength = 1 |

## `CoverageRequirement`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `"input_types" \| "entity_identity" \| "relationship_integrity" \| "accepted_transition" \| "failure_recovery" \| "saved_backup_recovery" \| "independent_composition"` |  |
| requirement | yes | `string` | minLength = 1 · maxLength = 2048 |
| browser_required | no | `boolean` | default = false |
| inspection_allowed | no | `boolean` | default = false |

## `Credential`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| source | yes | `"system_keyring" \| "env"` |  |
| kind | yes | [CredentialKind](#credentialkind) |  |
| label | no | `string` |  |
| env_var | no | `(string \| null)` |  |
| status | yes | `"available" \| "system_keyring_unavailable" \| "env_missing" \| "unavailable" \| "revoked"` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `CredentialCreate`

Type [KeyringCredentialCreate](#keyringcredentialcreate) or [EnvironmentCredentialCreate](#environmentcredentialcreate)

## `CredentialKind`

Type `"provider_api_key" \| "mcp_token" \| "mcp_oauth" \| "search_api_key" \| "github_token"`

## `Cursor`

Opaque cursor bound to the event epoch or pagination snapshot and query.

Type `string`

</details>

<a id="group-d"></a>

<details>
<summary>D · 10</summary>

## `DebugState`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| checkpoint_ref | yes | [CheckpointRef](#checkpointref) |  |
| superstep | yes | `integer` | minimum = 0 |
| next_nodes | yes | `Array<string>` |  |
| values | yes | [JsonObject](#jsonobject) |  |
| editable_fields | yes | `Array<string>` |  |
| debug_capabilities | yes | `Array<"state" \| "step" \| "node_breakpoints" \| "update">` |  |

## `DebugStep`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_version | yes | `integer` | minimum = 1 |
| expected_generation | yes | `integer` | minimum = 1 |
| checkpoint_ref | yes | [CheckpointRef](#checkpointref) |  |

## `DebugUpdate`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_version | yes | `integer` | minimum = 1 |
| expected_generation | yes | `integer` | minimum = 1 |
| checkpoint_ref | yes | [CheckpointRef](#checkpointref) |  |
| mode | yes | `"update" \| "skip"` |  |
| values | no | [JsonObject](#jsonobject) |  |
| node_id | no | `string` | minLength = 1 |
| replacement_output | no | [JsonValue](#jsonvalue) |  |

## `DelegationPolicy`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| enabled | no | `boolean` | default = false |
| template_refs | no | `Array<string>` | maxItems = 64 |

## `Development`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness | no | [HarnessPolicy](#harnesspolicy) or `null` | default = null |
| id | yes | `string` |  |
| session_id | yes | `string` |  |
| goal | yes | `string` | maxLength = 32768 |
| acceptance_criteria | no | `Array<string>` |  |
| status | no | `"open" \| "active" \| "waiting" \| "paused" \| "completed" \| "cancelled" \| "recovery_required"` | default = "open" |
| revision | no | `integer` | default = 1 |
| execution_epoch | no | `integer` | default = 0 |
| active_run_id | no | `(string \| null)` | default = null |
| created_at | yes | `string` |  |
| updated_at | yes | `string` |  |
| completed_at | no | `(string \| null)` | default = null |
| baseline_refresh_required | no | `boolean` | default = false |
| module_pipeline | no | [ModulePipelineState](#modulepipelinestate) or `null` | default = null |
| automatic_repair_limit | no | `integer` or `null` | default = null |
| automatic_repair_receipts | no | `Array<string>` | maxItems = 3 |
| verification_policy | no | [VerificationPolicy](#verificationpolicy) or `null` | default = null |

## `DevelopmentAbandon`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|

## `DevelopmentPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Development](#development) array |  |

## `Diagnostic`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| code | yes | `string` |  |
| message | yes | `string` |  |
| path | no | `(string \| null)` |  |
| severity | yes | `"error" \| "warning" \| "info"` |  |
| details | no | [JsonObject](#jsonobject) |  |

## `Digest`

SHA-256 of canonical content.

Type `string`

## `DiscoveredModel`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"discovered"` |  |
| name | yes | `string` | minLength = 1 |
| display_name | no | `(string \| null)` | default = null |
| created_at | no | `(string \| null)` | default = null |
| max_input_tokens | no | `integer` or `null` | default = null |
| max_output_tokens | no | `integer` or `null` | default = null |
| context_window_tokens | no | `integer` or `null` | default = null |
| context_window_kind | no | `("shared" \| "input" \| null)` | default = null |
| vision | no | `(boolean \| null)` | default = null |
| tool_calling | no | `(boolean \| null)` | default = null |
| structured_output | no | `(boolean \| null)` | default = null |
| reasoning | no | `(boolean \| null)` | default = null |
| reasoning_effort_levels | no | `(Array<string> \| null)` | default = null |
| reasoning_effort_default | no | `(string \| null)` | default = null |
| image_media_types | no | `(Array<string> \| null)` | default = null |
| input_modalities | no | `(Array<string> \| null)` | default = null |
| output_modalities | no | `(Array<string> \| null)` | default = null |
| metadata_sources | no | [ModelMetadataSource](#modelmetadatasource) array |  |
| capability_source | no | `"discovered"` | default = "discovered" |
| source | no | `"provider"` | default = "provider" |

</details>

<a id="group-e"></a>

<details>
<summary>E · 13</summary>

## `Edge`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| from | yes | `string` | minLength = 1 |
| to | yes | `string` | minLength = 1 |

## `EffectiveConfiguration`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| version | yes | `integer` | minimum = 1 |
| config_digest | yes | `string` |  |
| effective | yes | Map to [JsonValue](#jsonvalue) |  |
| source_layers | yes | [ResourceSource](#resourcesource) array |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |
| inherited | no | Map to [JsonValue](#jsonvalue) |  |
| overrides | no | Map to [JsonValue](#jsonvalue) |  |

## `EmbeddingProfile`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| base_url | yes | `string` | format = "uri" |
| model | yes | `string` | minLength = 1 |
| dimensions | yes | `integer` | Expected vector and Store index width, validated against the response.<br>minimum = 1 |
| request_dimensions | no | `integer` or `null` | Optional API dimensions parameter. When set, must equal dimensions; omitted or null sends no parameter. |
| credential_ref | no | [Id](#id) or `null` |  |

## `EnvironmentCredentialCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source | yes | `"env"` |  |
| kind | yes | [CredentialKind](#credentialkind) |  |
| write_scope | yes | [WriteScope](#writescope) |  |
| label | no | `string` |  |
| env_var | yes | `string` | pattern = "^[A-Za-z_][A-Za-z0-9_]*$" |

## `ErrorCode`

Type `"invalid_request" \| "invalid_workflow" \| "invalid_tool_group" \| "node_type_not_supported" \| "local_access_required" \| "permission_denied" \| "origin_rejected" \| "host_rejected" \| "resource_not_found" \| "session_busy" \| "approval_resolved" \| "run_generation_conflict" \| "merge_conflict" \| "idempotency_conflict" \| "event_cursor_expired" \| "snapshot_expired" \| "checkpoint_expired" \| "preview_expired" \| "version_conflict" \| "version_required" \| "capacity_exceeded" \| "dependency_unavailable" \| "system_keyring_unavailable" \| "env_missing" \| "model_capability_unsupported" \| "credential_unavailable" \| "unsupported_media_type" \| "payload_too_large" \| "range_not_satisfiable" \| "operation_result_unknown" \| "dependency_conflict" \| "internal_error"`

## `ErrorPolicy`

Type `({ "mode": "pause" \| "terminate" } \| { "mode": "skip"; "replacement_output": Schemas["JsonValue"] })`

## `ErrorResponse`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| error | yes | `{ "code": Schemas["ErrorCode"]; "message": string; "retryable": boolean; "request_id": Schemas["Id"]; "details"?: Schemas["JsonObject"]; [key: string]: unknown }` |  |

## `EventPosition`

Last event visible to this read. It cannot authorize an action or resume a stream.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| sequence | yes | `integer` | minimum = 0 |

## `ExecutionContext`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| mode | yes | [ExecutionMode](#executionmode) |  |
| environment_id | no | [Id](#id) or `null` |  |
| working_copy_id | no | [Id](#id) or `null` |  |
| trusted_host_mcp | no | `boolean` | default = false |

## `ExecutionMode`

Type `"trusted_local" \| "isolated"`

## `ExportJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"export"` |  |
| artifact_id | yes | [Id](#id) |  |
| format | yes | [FormatSelection](#formatselection) |  |

## `ExportOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| format | yes | [FormatSelection](#formatselection) |  |
| include_subagent_details | no | `boolean` | default = false |
| include_artifacts | no | `boolean` | default = false |
| include_images | no | `boolean` | default = false |

## `ExportSettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| max_bytes | no | `integer` | default = 67108864 · minimum = 1 |
| gist_file_bytes | no | `integer` | default = 1048576 · minimum = 1 |
| gist_total_bytes | no | `integer` | default = 5242880 · minimum = 1 |
| gist_max_files | no | `integer` | default = 20 · minimum = 1 |
| preview_ttl_seconds | no | `integer` | default = 1800 · minimum = 1 |

</details>

<a id="group-f"></a>

<details>
<summary>F · 13</summary>

## `FileBoundary`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| snapshot_id | yes | `string` | minLength = 1 |
| message_id | yes | `(string \| null)` |  |
| message_version | yes | `integer` or `null` |  |
| message_ordinal | yes | `integer` | minimum = 0 |
| at_requested_message | yes | `boolean` |  |
| digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| captured_at | yes | `string` | format = "date-time" |
| kind | yes | `"worktree" \| "snapshot"` |  |
| head | yes | `(string \| null)` |  |
| manifest_artifact_id | yes | `(string \| null)` |  |
| content_url | yes | `(string \| null)` |  |

## `FileChangeEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"files.changed"` |  |
| payload | yes | [FileChangeEventPayload](#filechangeeventpayload) |  |

## `FileChangeEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| operation_id | yes | [Id](#id) |  |
| workspace_id | yes | [Id](#id) or `null` |  |
| status | yes | `"succeeded" \| "unknown" \| "failed"` |  |

## `FileChangePreview`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| path | yes | `string` |  |
| page | no | [ChangeTextPage](#changetextpage) or `null` |  |
| diff | no | `string` | default = "" |
| added_lines | no | `integer` or `null` |  |
| deleted_lines | no | `integer` or `null` |  |
| binary | no | `boolean` | default = false |
| truncated | no | `boolean` | default = false |
| omitted_reason | no | `("binary" \| "size_limit" \| "line_limit" \| "comparison_limit" \| "metadata_only" \| "snapshot_unavailable" \| "intervening_changes" \| "conflict" \| null)` |  |
| before_artifact_id | no | `(string \| null)` |  |
| after_artifact_id | no | `(string \| null)` |  |

## `FileScopeAllow`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"file" \| "subtree"` |  |
| path | yes | `string` |  |
| operations | yes | `Array<"create" \| "write" \| "delete">` | minItems = 1 · maxItems = 3 |

## `FileScopeTarget`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"file" \| "subtree"` |  |
| path | yes | `string` |  |

## `FileState`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"file" \| "directory"` |  |
| digest | no | `(string \| null)` | default = null |
| byte_length | no | `integer` or `null` | default = null |
| executable | no | `(boolean \| null)` | default = null |

## `ForkCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| preview_id | yes | `string` | minLength = 1 |
| history_prefix_hash | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| title | no | `string` | default = "" |

## `ForkJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"fork"` | default = "fork" |
| session_id | yes | `string` | minLength = 1 |
| working_copy_id | yes | `(string \| null)` |  |
| projection_boundary | yes | `(string \| null)` |  |
| root_path | no | `(string \| null)` | default = null |

## `ForkPreview`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | minLength = 1 |
| version | yes | `integer` | default = 1 · minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| preview_id | yes | `string` | minLength = 1 |
| history_prefix_hash | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| requested_message_id | yes | `string` | minLength = 1 |
| projection_boundary | yes | `(string \| null)` |  |
| omitted_open_group_ids | yes | `Array<string>` |  |
| omitted_message_ids | no | `Array<string>` |  |
| file_snapshot_ref | yes | `(string \| null)` |  |
| available_snapshot_ids | yes | `Array<string>` |  |
| available_snapshots | no | [FileBoundary](#fileboundary) array |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |
| expires_at | yes | `string` | format = "date-time" |

## `ForkPreviewCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| message_id | yes | `string` | minLength = 1 |
| expected_message_version | yes | `integer` | minimum = 1 |

## `ForkSettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| preview_ttl_seconds | no | `integer` | default = 1800 · minimum = 1 |
| max_preview_messages | no | `integer` | default = 10000 · minimum = 1 |
| max_preview_bytes | no | `integer` | default = 16777216 · minimum = 1 |
| max_tree_sessions | no | `integer` | default = 1000 · minimum = 1 |

## `FormatSelection`

Type `"html" \| "markdown" \| "json"`

</details>

<a id="group-g"></a>

<details>
<summary>G · 5</summary>

## `GitChangedFile`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| path | yes | `string` |  |
| area | yes | `"staged" \| "unstaged" \| "untracked" \| "conflicted"` |  |
| status | yes | `string` |  |
| added_lines | no | `integer` or `null` |  |
| deleted_lines | no | `integer` or `null` |  |
| binary | no | `boolean` | default = false |

## `GitJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"git"` |  |
| operation_id | yes | [Id](#id) |  |
| head | yes | `string` |  |
| branch | yes | `string` |  |
| diagnostics | no | [Diagnostic](#diagnostic) array | Diagnostics observed while executing or restoring the Git operation.<br>default = [] |

## `GitOperationCreate`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| action | yes | `"commit" \| "push" \| "pull"` |  |
| target | yes | `string` | Registered workspace repository or working-copy ID. |
| branch | yes | `string` | minLength = 1 |
| expected_head | yes | `string` | minLength = 1 |
| message | no | `string` | minLength = 1 |
| remote | no | `string` |  |
| force | no | `boolean` | default = false |

## `Grant`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| scope | yes | [Scope](#scope) |  |
| scope_id | yes | [Id](#id) |  |
| fingerprint | yes | [Digest](#digest) |  |
| target | yes | [JsonObject](#jsonobject) |  |
| execution_context | yes | [ExecutionContext](#executioncontext) |  |
| source_grant_id | no | [Id](#id) or `null` |  |
| revoked_at | yes | `(string \| null)` |  |
| expires_at | yes | `(string \| null)` |  |

## `GrantPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Grant](#grant) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

</details>

<a id="group-h"></a>

<details>
<summary>H · 156</summary>

## `HarnessPolicy`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| version | no | `1 \| 2 \| 3` | default = 1 |
| mode | yes | `"standard" \| "sim"` |  |
| source | yes | `"draft" \| "workspace" \| "user" \| "default"` |  |
| disabled | no | `Array<"sim_harness" \| "compact_prompts" \| "dynamic_tools" \| "working_context" \| "resource_feedback" \| "automatic_evidence_binding" \| "simplified_execution">` | default = [] |

## `Health`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| status | yes | `"ok" \| "degraded" \| "unavailable"` |  |
| service_version | yes | `string` |  |
| storage | yes | `"ready" \| "unavailable"` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `HttpConnectionConfig`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| transport | yes | `"streamable_http" \| "sse"` |  |
| url | yes | `string` | format = "uri" |
| headers | no | `{ [key: string]: string }` |  |
| auth | yes | [McpAuthConfig](#mcpauthconfig) |  |

## `HyperAcceptanceAssignment`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| requirement_id | yes | `string` |  |
| text | yes | `string` |  |
| owner_task_id | yes | `string` |  |
| owner_outcome | yes | `string` |  |
| owner_workspace_name | yes | `string` |  |
| participant_task_ids | yes | `Array<string>` |  |
| source_report_id | yes | `string` |  |
| previous_owner | no | [HyperRequirementParticipant](#hyperrequirementparticipant) or `null` |  |

## `HyperAdoptionCandidate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| session_id | yes | `string` |  |
| session_title | yes | `string` |  |
| development_id | yes | `string` |  |
| goal | yes | `string` |  |
| run_id | yes | `string` |  |
| run_status | no | `"queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "paused" \| "succeeded"` | default = "succeeded" |
| source_version | yes | `string` |  |

## `HyperAdoptionPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperAdoptionCandidate](#hyperadoptioncandidate) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperAgentPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperAgentSummary](#hyperagentsummary) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperAgentSummary`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| session_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| session_title | yes | `string` |  |
| updated_at | yes | `string` | format = "date-time" |
| run_id | yes | `(string \| null)` |  |
| run_status | yes | `("queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required" \| null)` |  |

## `HyperBrowserObservation`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source | yes | [HyperServiceVersion](#hyperserviceversion) |  |
| service_entry | yes | `string` |  |
| page_digest | yes | `(string \| null)` |  |
| mount | yes | `string` |  |
| checks | yes | [HyperJointCheck](#hyperjointcheck) array |  |

## `HyperCheckSummary`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | yes | `string` |  |
| status | yes | `"passed" \| "failed" \| "blocked" \| "skipped" \| "missing" \| "stale"` |  |
| required | yes | `boolean` |  |

## `HyperContextClearReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| context_epoch | yes | `integer` | minimum = 1 |
| restarted_decisions | yes | `integer` | minimum = 0 |

## `HyperContextDecision`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| provider_id | yes | `string` |  |
| endpoint_ref | yes | `string` |  |
| id | yes | `string` |  |
| decision_id | yes | `string` |  |
| job_id | yes | `string` |  |
| kind | yes | `"planning" \| "report_review"` |  |
| model_ref | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| requirements_revision | yes | `integer` | minimum = 1 |
| control_epoch | yes | `integer` | minimum = 1 |
| context_epoch | yes | `integer` | minimum = 1 |
| source_count | yes | `integer` | minimum = 0 |
| prepared_at | yes | `string` | format = "date-time" |

## `HyperContextEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"hyper.context.recorded"` |  |
| payload | yes | [HyperContextEventPayload](#hypercontexteventpayload) |  |

## `HyperContextEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength = 1 |
| decision_id | yes | `string` | minLength = 1 |
| context_epoch | yes | `integer` | minimum = 1 |

## `HyperContextInputPassages`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| input_id | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| mode | yes | `"full" \| "excerpts"` |  |
| original_differs | no | `boolean` | default = false |
| items | yes | [HyperContextPassage](#hypercontextpassage) array |  |
| next_cursor | no | `string` or `null` |  |

## `HyperContextPassage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| start | yes | `integer` | minimum = 0 |
| end | yes | `integer` | minimum = 0 |
| text | yes | `string` |  |

## `HyperContextSource`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| has_planning_passages | no | `boolean` | default = false |
| kind | yes | `"user_input" \| "workspace_report" \| "delivery" \| "file_handoff" \| "requirement" \| "work_item" \| "memory"` |  |
| resource_id | yes | `string` |  |
| version | yes | `integer` | minimum = 1 |
| digest | yes | `string` |  |
| policy_revision | yes | `integer` | minimum = 1 |
| included | yes | `boolean` |  |
| available | no | `boolean` | default = true |
| projection_digest | no | `(string \| null)` |  |
| label | no | `(string \| null)` |  |
| input_id | no | `(string \| null)` |  |
| input_revision | no | `integer` or `null` |  |
| input_digest | no | `(string \| null)` |  |
| start_offset | no | `integer` or `null` |  |
| end_offset | no | `integer` or `null` |  |
| report | no | [HyperReportReference](#hyperreportreference) or `null` |  |
| retrieval_method | no | `("keyword" \| "semantic" \| null)` |  |

## `HyperContextSources`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperContextSource](#hypercontextsource) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperConversation`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| topic | no | `(string \| null)` | Short current subject, available with include_activity. |
| unread | no | [HyperUnreadMessages](#hyperunreadmessages) array or `null` | Unread scopes, newest first. Available with include_activity. |
| id | yes | `string` |  |
| title | yes | `string` |  |
| latest_objective_id | yes | `(string \| null)` |  |
| objective_count | yes | `integer` | minimum = 0 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |

## `HyperConversationEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"hyper.conversation.changed"` |  |
| payload | yes | [HyperConversationEventPayload](#hyperconversationeventpayload) |  |

## `HyperConversationEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| conversation_id | yes | `string` | minLength = 1 |
| deleted | no | `boolean` | True when the conversation and its goals have been removed from coordination. |

## `HyperConversationInput`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| planning | no | [HyperPlanningReceipt](#hyperplanningreceipt) or `null` | Summary only, when requested, available and visible in the original objective. |
| workspace_registrations | no | [HyperWorkspaceRegistrationState](#hyperworkspaceregistrationstate) array | Directory operations from this user input, in creation order. |
| id | yes | `string` | minLength = 1 |
| objective_id | yes | `string` | minLength = 1 |
| text | yes | `string` |  |
| created_at | yes | `string` | format = "date-time" |
| inquiry | no | [HyperInquiryReceipt](#hyperinquiryreceipt) or `null` |  |

## `HyperConversationInputPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperConversationInput](#hyperconversationinput) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperConversationJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | no | `"hyper_conversation"` | default = "hyper_conversation" |
| turn_id | yes | `string` | minLength = 1 |
| model_ref | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| fallback | no | [HyperModelFallback](#hypermodelfallback) or `null` |  |
| usage | no | [Usage](#usage) |  |

## `HyperConversationPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperConversation](#hyperconversation) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperConversationRead`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| objective_id | no | `(string \| null)` |  |
| token | yes | `string` | minLength = 1 · maxLength = 128 |

## `HyperConversationReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| conversation_id | yes | `string` | minLength = 1 |
| turn_id | yes | `string` | minLength = 1 |

## `HyperConversationTurn`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| planning | no | [HyperPlanningReceipt](#hyperplanningreceipt) or `null` | Summary only, when requested, available and visible in the original objective. |
| workspace_registrations | no | [HyperWorkspaceRegistrationState](#hyperworkspaceregistrationstate) array | Directory operations from this user input, in creation order. |
| reply_to | no | [HyperMessageQuote](#hypermessagequote) or `null` |  |
| id | yes | `string` | minLength = 1 |
| conversation_id | yes | `string` | minLength = 1 |
| text | yes | `string` |  |
| status | yes | `"pending" \| "reply" \| "clarify" \| "delegated" \| "failed"` |  |
| created_at | yes | `string` | format = "date-time" |
| responded_at | no | `(string \| null)` |  |
| reply | no | `(string \| null)` |  |
| model_ref | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| objective_id | no | `(string \| null)` |  |
| input_id | no | `(string \| null)` |  |
| activity | no | `("queued" \| "running" \| "cancelling" \| null)` |  |

## `HyperConversationTurnPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperConversationTurn](#hyperconversationturn) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperCoordinationJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| fallback | no | [HyperModelFallback](#hypermodelfallback) or `null` |  |
| history_window | no | [HyperPlanningWindow](#hyperplanningwindow) or `null` |  |
| memory_retrieval | no | [HyperMemoryRetrieval](#hypermemoryretrieval) or `null` |  |
| kind | no | `"hyper_coordination"` | default = "hyper_coordination" |
| objective_id | yes | `string` | minLength = 1 |
| input_revision | yes | `integer` | minimum = 1 |
| model_ref | no | `(string \| null)` |  |
| plan | no | [HyperPlan](#hyperplan) or `null` |  |
| reason | no | `(string \| null)` |  |
| source_refs | no | `Array<string>` |  |
| usage | no | [Usage](#usage) |  |

## `HyperDeliveryOutcome`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| peer_evidence | no | [HyperWorkspaceEvidence](#hyperworkspaceevidence) array | Other workspaces' current, individually verified replies to this exact requirement. |
| synthesis | no | [HyperSynthesis](#hypersynthesis) or `null` |  |
| joint_check | no | [HyperJointCheck](#hyperjointcheck) or `null` |  |
| id | yes | `string` |  |
| requirement | yes | `string` |  |
| required | no | `boolean` | default = true |
| state | yes | `"local_verified" \| "joint_verified" \| "evidence_stale" \| "review_required" \| "optional_not_delivered" \| "coordinator_verified"` |  |
| reply | no | [HyperReportReference](#hyperreportreference) or `null` | default = null |
| check | no | `(string \| null)` | default = null |
| verification_summary | no | `(string \| null)` | default = null |
| source_citations_verified | no | `boolean` | default = false |
| snapshot_digest | no | `(string \| null)` | default = null |
| process_ids | no | `Array<string>` |  |
| file_version | no | [HyperSourceVersion](#hypersourceversion) or `null` | default = null |

## `HyperDeliveryOutcomePage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperDeliveryOutcome](#hyperdeliveryoutcome) array |  |
| next_cursor | yes | `(string \| null)` |  |

## `HyperDeliveryReference`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| message_id | yes | `string` |  |
| message_version | yes | `integer` | minimum = 1 |
| message_digest | yes | `string` |  |
| verification_status | yes | `"completed" \| "incomplete" \| "not_applicable"` |  |
| file_count | yes | `integer` | minimum = 0 |
| user_ended | no | `(boolean \| null)` | default = null |

## `HyperDeliveryReporting`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| synthesis | no | `Array<string>` |  |
| fields | no | `Array<"outcomes" \| "versions" \| "verification" \| "limitations">` |  |
| notes | no | `Array<string>` |  |

## `HyperDependencyChange`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| edge_id | yes | `string` |  |
| rule_id | yes | `string` |  |
| required_result | yes | `string` |  |
| supplier | yes | [HyperRequirementParticipant](#hyperrequirementparticipant) |  |
| recipient | yes | [HyperRequirementParticipant](#hyperrequirementparticipant) |  |
| previous_supplier | no | [HyperRequirementParticipant](#hyperrequirementparticipant) or `null` |  |
| previous_edge_id | no | `(string \| null)` |  |
| source_report_id | yes | `string` |  |
| source_report | no | [HyperReportReference](#hyperreportreference) or `null` |  |

## `HyperDispatchEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"hyper.dispatch.changed"` |  |
| payload | yes | [HyperDispatchEventPayload](#hyperdispatcheventpayload) |  |

## `HyperDispatchEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength = 1 |
| task_id | yes | `string` | minLength = 1 |
| state | yes | `"leased" \| "released"` |  |

## `HyperEpochRequest`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |

## `HyperExecutionCapacity`

All objectives and ordinary sessions share these service slots. Queued managed reservations count once.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| service_limit | yes | `integer` | minimum = 1 |
| managed_limit | yes | `integer` | Effective managed limit after applying the service limit.<br>minimum = 1 |
| foreground_active | yes | `integer` | minimum = 0 |
| managed_executing | yes | `integer` | Includes unsettled work that still holds a slot.<br>minimum = 0 |
| managed_reserved | yes | `integer` | minimum = 0 |
| available | yes | `integer` | Capacity for additional managed admissions under both limits.<br>minimum = 0 |

## `HyperExecutionPreferences`

Receiver preferences, independently of authorization and the coordinator model.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default = null |
| model_ref | no | `(string \| null)` |  |
| reasoning_effort | no | `(string \| null)` |  |
| permission_level | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| verification_strategy | no | `("standard" \| "goal" \| null)` | default = null |

## `HyperExecutionResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| session_id | yes | `string` or `null` |  |
| status | yes | `"completed" \| "failed" \| "incomplete"` |  |
| verification_status | no | `"completed" \| "incomplete" \| "not_applicable" \| null` | Verification on the original workspace reply. Omitted for legacy summaries or absent receipts. |
| verification_issue | no | `"failed" \| "blocked" \| "stale" \| null` | Current required check blocking the recorded workspace reply. Omitted when hidden, unclassified or unavailable. |

## `HyperExperienceJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | no | `"hyper_experience"` | default = "hyper_experience" |
| report_id | yes | `string` | minLength = 1 |
| proposed | no | `integer` | default = 0 · minimum = 0 |
| reason | no | `(string \| null)` | default = null |
| usage | no | [Usage](#usage) |  |

## `HyperFileHandoff`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| producer_workspace_id | yes | `string` | minLength = 1 |
| recipient_workspace_id | yes | `string` | minLength = 1 |
| path | yes | `string` | minLength = 1 |
| required_result | no | `(string \| null)` |  |

## `HyperFileHandoffState`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| producer_workspace_id | yes | `string` | minLength = 1 |
| recipient_workspace_id | yes | `string` | minLength = 1 |
| path | yes | `string` | minLength = 1 |
| required_result | no | `(string \| null)` | default = null |
| id | yes | `string` | minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| status | yes | `"active" \| "revoked" \| "review_required" \| "superseded"` |  |
| producer_name | yes | `string` |  |
| recipient_name | yes | `string` |  |

## `HyperFinalNotice`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| synthesis | no | [HyperSynthesis](#hypersynthesis) or `null` |  |
| reporting | no | [HyperDeliveryReporting](#hyperdeliveryreporting) or `null` | default = null |
| id | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| requirements_revision | yes | `integer` | minimum = 1 |
| outcome_count | yes | `integer` | minimum = 1 |
| unverified_optional_count | no | `integer` | default = 0 · minimum = 0 |
| published_at | yes | `string` | format = "date-time" |
| joint_reports | no | [HyperFinalReport](#hyperfinalreport) array |  |

## `HyperFinalReport`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| process_id | yes | `string` |  |
| artifact_id | yes | `string` |  |

## `HyperHandoffFileSource`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_id | yes | `string` | minLength = 1 |
| session_id | yes | `string` | minLength = 1 |
| run_id | yes | `string` | minLength = 1 |
| generation | yes | `integer` | minimum = 1 |
| message_id | yes | `string` | minLength = 1 |
| path | yes | `string` | minLength = 1 |
| digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| revalidated | yes | `boolean` |  |

## `HyperHandoffReference`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | minLength = 1 |
| path | yes | `string` | minLength = 1 |
| digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| publication_version | yes | `integer` | minimum = 1 |

## `HyperInputDelivery`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| continue_from | no | [HyperReportReference](#hyperreportreference) or `null` |  |
| work_item_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| outcome | yes | `string` |  |
| session_id | yes | `(string \| null)` |  |
| state | yes | `"pending" \| "held" \| "delivered" \| "cancelled" \| "superseded"` |  |
| reason | no | `(string \| null)` |  |

## `HyperInputEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"hyper.input.changed"` |  |
| payload | yes | [HyperInputEventPayload](#hyperinputeventpayload) |  |

## `HyperInputEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| input_id | yes | `string` | minLength = 1 |
| input_revision | yes | `integer` | minimum = 1 |

## `HyperInputPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperInputSummary](#hyperinputsummary) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperInputReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| input_id | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| version | yes | `integer` | minimum = 1 |

## `HyperInputSubmit`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| reply_to | no | [HyperMessageQuote](#hypermessagequote) or `null` | Optional quote for a conversation message. The server validates its source in the same conversation. |
| interpretation | no | `("conversation" \| null)` |  |
| continue_from | no | [HyperReportReference](#hyperreportreference) or `null` |  |
| file_handoffs | no | [HyperFileHandoff](#hyperfilehandoff) array |  |
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| text | yes | `string` | minLength = 1 |
| execution_settings | no | [HyperExecutionPreferences](#hyperexecutionpreferences) or `null` |  |
| new_task_settings | no | [HyperExecutionPreferences](#hyperexecutionpreferences) or `null` | Settings for a new objective delegated from a conversation message. Requires conversation interpretation and is mutually exclusive with execution_settings. |

## `HyperInputSummary`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| reply_to | no | [HyperMessageQuote](#hypermessagequote) or `null` |  |
| reporting | no | [HyperDeliveryReporting](#hyperdeliveryreporting) or `null` | default = null |
| additional_targets_plan_revision | no | `integer` or `null` | Active plan extended by this original user input. |
| workspace_registrations | no | [HyperWorkspaceRegistrationState](#hyperworkspaceregistrationstate) array |  |
| profile_edit | no | [HyperProfileEdit](#hyperprofileedit) or `null` |  |
| inquiry | no | [HyperInquiryReceipt](#hyperinquiryreceipt) or `null` |  |
| id | yes | `string` |  |
| issuer_kind | yes | `"user" \| "coordinator"` |  |
| text | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| delivery_state | yes | `string` |  |
| deliveries | no | [HyperInputDelivery](#hyperinputdelivery) array |  |
| setting_changes | no | [HyperTaskSettingsReceipt](#hypertasksettingsreceipt) array | Work-item configuration decisions recorded at the time of this user message. |
| completions | no | [HyperFinalNotice](#hyperfinalnotice) array |  |
| execution_settings | yes | [HyperExecutionPreferences](#hyperexecutionpreferences) or `null` |  |
| file_handoffs | no | [HyperFileHandoffState](#hyperfilehandoffstate) array |  |
| created_at | yes | `string` | format = "date-time" |
| planning | no | [HyperPlanningReceipt](#hyperplanningreceipt) or `null` |  |

## `HyperInquiryReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| fallback | no | [HyperModelFallback](#hypermodelfallback) or `null` |  |
| responded_at | no | `(string \| null)` |  |
| dependency_changes | no | [HyperDependencyChange](#hyperdependencychange) array |  |
| assignments | no | [HyperAcceptanceAssignment](#hyperacceptanceassignment) array |  |
| id | yes | `string` |  |
| kind | yes | `"status" \| "review"` |  |
| snapshot | yes | [HyperProgressSnapshot](#hyperprogresssnapshot) |  |
| status | yes | `"recorded" \| "queued" \| "running" \| "answered" \| "blocked" \| "superseded"` |  |
| model_ref | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| analysis | no | [HyperReviewAdvice](#hyperreviewadvice) or `null` |  |
| sources | no | [HyperReportReference](#hyperreportreference) array |  |

## `HyperInstructionPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperInstructionReceipt](#hyperinstructionreceipt) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperInstructionReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| source_input_id | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| message_id | yes | `string` |  |
| message_version | yes | `integer` | minimum = 1 |
| message_digest | yes | `string` |  |
| turn_id | yes | `string` |  |
| text | yes | `string` |  |
| status | no | `"delivered"` | default = "delivered" |
| delivered_at | yes | `string` | format = "date-time" |
| source_excerpt | no | `(string \| null)` | Verified portion of the follow-up actually forwarded to this work item. |
| reply | no | [HyperInstructionReply](#hyperinstructionreply) or `null` |  |

## `HyperInstructionReply`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |
| message_id | yes | `string` |  |
| message_version | yes | `integer` | minimum = 1 |
| message_digest | yes | `string` |  |
| replied_at | yes | `string` | format = "date-time" |
| excerpt | yes | `string` | maxLength = 220 |
| summary | no | `(string \| null)` |  |

## `HyperInstructionSource`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| input_id | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| database_epoch | yes | `string` |  |

## `HyperJointAttempt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |
| process_id | yes | `string` |  |
| operation_id | yes | `string` |  |
| snapshot_id | yes | `string` |  |
| snapshot_digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| report_artifact_id | yes | `string` |  |
| page_digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| source | yes | [HyperServiceVersion](#hyperserviceversion) |  |
| check | yes | [HyperJointCheck](#hyperjointcheck) |  |

## `HyperJointAttemptPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperJointAttempt](#hyperjointattempt) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperJointCheck`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| value_confirmed | no | `boolean` | default = false |
| resource_confirmed | no | `boolean` | default = false |
| requirement | yes | `string` |  |
| browser_step | yes | `integer` | minimum = 0 |
| status | yes | `"passed" \| "failed"` |  |
| write | yes | [HyperServiceExchange](#hyperserviceexchange) |  |
| read | yes | [HyperServiceExchange](#hyperserviceexchange) |  |

## `HyperLatestProgressReport`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| report | yes | [HyperProgressReportPreview](#hyperprogressreportpreview) or `null` |  |

## `HyperMemoryRetrieval`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| provider_id | yes | `string` |  |
| model | yes | `string` |  |
| status | yes | `"searched" \| "unavailable" \| "source_changed"` |  |
| indexed_items | no | `integer` | default = 0 · minimum = 0 |
| semantic_hits | no | `integer` | default = 0 · minimum = 0 |
| elapsed_ms | no | `integer` | default = 0 · minimum = 0 |
| usage | no | [Usage](#usage) |  |

## `HyperMessageQuote`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| message_id | yes | `string` | minLength = 1 · maxLength = 256 |
| excerpt | yes | `string` | minLength = 1 · maxLength = 240 |
| objective_id | no | `(string \| null)` | Source objective resolved by the server. Omitted for conversation-only messages. |
| source_task_id | no | `(string \| null)` | Workspace work item resolved by the server for a progress report. |

## `HyperModelFallback`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| from_model_ref | yes | `string` | minLength = 1 |
| model_ref | yes | `string` | minLength = 1 |
| provider_id | yes | `string` | minLength = 1 |
| provider_name | no | `(string \| null)` |  |
| endpoint_ref | yes | `string` | minLength = 1 |
| reason | yes | `string` | minLength = 1 |

## `HyperModelPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| enabled | no | `boolean` |  |
| dispatch_enabled | no | `boolean` |  |
| max_active_work_items | no | `integer` | minimum = 1 |
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| coordinator_model_ref | no | `(string \| null)` |  |

## `HyperNotification`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| objective_id | yes | `string` |  |
| objective_title | yes | `string` |  |
| purpose | yes | `"approval" \| "question" \| "workspace_choice" \| "blocked" \| "stage" \| "final" \| "workspace_report" \| "execution_summary" \| "milestone"` |  |
| subject_id | yes | `string` |  |
| state | yes | `"pending" \| "resolved" \| "recorded" \| "unavailable" \| "review_required"` |  |
| semantic_revision | yes | `integer` | minimum = 1 |
| read_revision | yes | `integer` | minimum = 0 |
| published_at | yes | `string` | format = "date-time" |
| source_count | yes | `integer` | minimum = 0 |
| source | no | [HyperNotificationSource](#hypernotificationsource) or `null` |  |
| stage_previews | no | [HyperNotificationSource](#hypernotificationsource) array | Version-bound excerpts for the conversation when requested.<br>maxItems = 3 |
| execution_summary | no | [HyperExecutionResult](#hyperexecutionresult) array | Recorded outcomes of ordinary work item execution. Formal acceptance is tracked separately. |

## `HyperNotificationEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"hyper.notification.published" \| "hyper.notification.changed"` |  |
| payload | yes | [HyperNotificationEventPayload](#hypernotificationeventpayload) |  |

## `HyperNotificationEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | no | `string` | Database generation of the notification change. Older events may omit it.<br>minLength = 1 · maxLength = 256 |
| objective_id | yes | `string` | minLength = 1 |
| notification_id | yes | `string` | minLength = 1 |
| semantic_revision | yes | `integer` | minimum = 1 |

## `HyperNotificationMember`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| state | yes | `"pending" \| "resolved" \| "recorded" \| "unavailable" \| "review_required"` |  |
| source | no | [HyperNotificationSource](#hypernotificationsource) or `null` |  |

## `HyperNotificationPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperNotification](#hypernotification) array |  |
| unread_count | yes | `integer` | minimum = 0 |
| event_position | no | [EventPosition](#eventposition) or `null` | Returned only when include_event_position is true. |
| reminder_count | no | `integer` or `null` | Returned when the client requests the preference-filtered reminder count. |
| next_cursor | no | `(string \| null)` |  |

## `HyperNotificationPreferences`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| version | yes | `integer` | minimum = 1 |
| progress_in_conversation | no | `boolean` | default = true |
| stage_badge | no | `boolean` | default = true |

## `HyperNotificationPreferencesPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| progress_in_conversation | no | `boolean` |  |
| stage_badge | no | `boolean` |  |

## `HyperNotificationRead`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| semantic_revision | yes | `integer` | minimum = 1 |

## `HyperNotificationReadReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| notification_id | yes | `string` |  |
| objective_id | yes | `string` |  |
| read_revision | yes | `integer` | minimum = 1 |

## `HyperNotificationSource`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"approval" \| "question" \| "message" \| "run" \| "target" \| "working_copy" \| "workspace_report"` |  |
| id | yes | `string` |  |
| version | yes | `integer` | minimum = 1 |
| task_id | no | `(string \| null)` |  |
| workspace_id | no | `(string \| null)` |  |
| workspace_name | no | `(string \| null)` |  |
| session_id | no | `(string \| null)` |  |
| run_id | no | `(string \| null)` |  |
| generation | no | `integer` or `null` |  |
| label | no | `(string \| null)` |  |
| digest | no | `(string \| null)` |  |
| report_kind | no | `("result" \| "needs_decision" \| null)` |  |
| milestone | no | `("checking" \| "rechecking" \| "repairing" \| null)` |  |
| count | no | `integer` or `null` |  |

## `HyperNotificationSources`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperNotificationMember](#hypernotificationmember) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperObjectiveContext`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| database_epoch | yes | `string` |  |
| context_epoch | yes | `integer` | minimum = 1 |
| items | yes | [HyperContextDecision](#hypercontextdecision) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperObjectiveDetail`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| synthesis | no | [HyperSynthesis](#hypersynthesis) or `null` |  |
| conversation_id | no | `(string \| null)` |  |
| directory_status | no | `("queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "created" \| "registered" \| "reused" \| null)` |  |
| restore_id | no | `(string \| null)` |  |
| has_reviewed_tasks | no | `boolean` | default = false |
| id | yes | `string` |  |
| title | yes | `string` |  |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| closure | yes | `string` |  |
| review_required | yes | `boolean` |  |
| input_revision | yes | `integer` | minimum = 1 |
| requirements_revision | yes | `integer` | minimum = 1 |
| context_epoch | yes | `integer` | minimum = 1 |
| control_epoch | yes | `integer` | minimum = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| completion | no | [HyperFinalNotice](#hyperfinalnotice) or `null` |  |
| unassigned_required | yes | `integer` | minimum = 0 |
| work_item_count | yes | `integer` | minimum = 0 |
| planning | no | [HyperPlanningReceipt](#hyperplanningreceipt) or `null` |  |

## `HyperObjectiveEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"hyper.objective.changed"` |  |
| payload | yes | [HyperObjectiveEventPayload](#hyperobjectiveeventpayload) |  |

## `HyperObjectiveEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| intent | no | `"active" \| "paused" \| "stopped"` |  |

## `HyperObjectivePage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperObjectiveSummary](#hyperobjectivesummary) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperObjectiveSummary`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| conversation_id | no | `(string \| null)` |  |
| directory_status | no | `("queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "created" \| "registered" \| "reused" \| null)` |  |
| id | yes | `string` |  |
| title | yes | `string` |  |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| closure | yes | `string` |  |
| review_required | yes | `boolean` |  |
| input_revision | yes | `integer` | minimum = 1 |
| requirements_revision | yes | `integer` | minimum = 1 |
| context_epoch | yes | `integer` | minimum = 1 |
| control_epoch | yes | `integer` | minimum = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |

## `HyperPendingSubject`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| version | yes | `integer` | minimum = 1 |
| label | no | `(string \| null)` | default = null |

## `HyperPlan`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| summary | yes | `string` | minLength = 1 |
| proposals | yes | [HyperProposal](#hyperproposal) array | minItems = 1 |
| dependencies | no | [HyperPlanDependency](#hyperplandependency) array or `null` |  |
| source_assignments | no | [HyperSourceAssignment](#hypersourceassignment) array or `null` |  |

## `HyperPlanDependency`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| upstream_index | yes | `integer` | minimum = 0 |
| downstream_index | yes | `integer` | minimum = 0 |
| required_result | yes | `string` | minLength = 1 |

## `HyperPlanningRange`

Half-open character range in an authorized input projection.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| start | yes | `integer` | minimum = 0 |
| end | yes | `integer` | minimum = 0 |

## `HyperPlanningReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| fallback | no | [HyperModelFallback](#hypermodelfallback) or `null` |  |
| responded_at | no | `(string \| null)` |  |
| input_revision | yes | `integer` | minimum = 1 |
| status | yes | `"queued" \| "planning" \| "proposed" \| "blocked" \| "held" \| "cancelled" \| "superseded"` |  |
| job_id | yes | `(string \| null)` |  |
| model_ref | yes | `(string \| null)` |  |
| provider_name | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| plan | no | [HyperPlan](#hyperplan) or `null` |  |
| summary | no | `(string \| null)` |  |

## `HyperPlanningWindow`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 |
| context_epoch | yes | `integer` | minimum = 0 |
| sources | yes | [HyperPlanningWindowSource](#hyperplanningwindowsource) array |  |
| latest_sent_in_full | no | `boolean` | default = false |

## `HyperPlanningWindowSource`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| input_id | yes | `string` | minLength = 1 |
| input_revision | yes | `integer` | minimum = 1 |
| projection_digest | yes | `string` | minLength = 1 |
| read_ranges | no | [HyperPlanningRange](#hyperplanningrange) array |  |
| selected_ranges | no | [HyperPlanningRange](#hyperplanningrange) array |  |

## `HyperPrerequisite`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| upstream_outcome | yes | `string` |  |
| upstream_task_id | yes | `(string \| null)` |  |
| required_result | yes | `string` |  |
| state | yes | `"awaiting_workspace" \| "awaiting_delivery" \| "available" \| "read" \| "review_required"` |  |
| handoff | no | [HyperHandoffReference](#hyperhandoffreference) or `null` |  |

## `HyperPrerequisitePage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperPrerequisite](#hyperprerequisite) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperProfileEdit`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| workspace_version | yes | `integer` | minimum = 1 |
| action | yes | `"add" \| "rename" \| "remove"` |  |
| alias | yes | `string` |  |
| previous_alias | no | `(string \| null)` |  |

## `HyperProgressHighlight`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| outcome | yes | `string` |  |
| activity | yes | `string` |  |

## `HyperProgressReportPreview`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | yes | `integer` | minimum = 1 |
| digest | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| task_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |
| excerpt | yes | `string` | maxLength = 180 |
| created_at | yes | `string` | format = "date-time" |

## `HyperProgressSnapshot`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| captured_at | yes | `string` | format = "date-time" |
| plan_revision | yes | `integer` | minimum = 1 |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| closure | yes | `"open" \| "completed"` |  |
| review_required | yes | `boolean` |  |
| unassigned_required | yes | `integer` | minimum = 0 |
| activities | yes | `{ [key: string]: number }` |  |
| highlights | no | [HyperProgressHighlight](#hyperprogresshighlight) array |  |
| delivery_id | no | `(string \| null)` |  |
| delivery_revision | no | `integer` or `null` |  |
| verified_count | no | `integer` or `null` |  |

## `HyperProposal`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| outcome | yes | `string` | minLength = 1 |
| workspace_reference | yes | `(string \| null)` |  |

## `HyperPurposeDecision`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| decision | yes | `"accept" \| "ignore"` |  |
| source_id | yes | `string` | minLength = 1 |
| source_version | yes | `integer` | minimum = 1 |
| source_digest | yes | `string` | minLength = 1 |

## `HyperPurposeDecisionReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| suggestion_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| version | yes | `integer` | minimum = 1 |
| decision | yes | `"accept" \| "ignore"` |  |
| source_id | yes | `string` |  |
| decided_at | yes | `string` | format = "date-time" |

## `HyperPurposeEvidence`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | yes | `integer` | minimum = 1 |
| digest | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| task_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |
| objective_id | yes | `string` |  |
| reported_at | yes | `string` | format = "date-time" |
| summary | yes | `string` |  |

## `HyperPurposeSuggestion`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| description | yes | `string` |  |
| source | yes | [HyperPurposeEvidence](#hyperpurposeevidence) |  |

## `HyperReportReference`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | yes | `integer` | minimum = 1 |
| digest | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| task_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |

## `HyperRequirement`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| separate_acceptance | no | `boolean` | Each listed workspace is separately responsible for accepting this requirement.<br>default = false |
| peer_evidence | no | [HyperWorkspaceEvidence](#hyperworkspaceevidence) array | Other workspaces' individual replies, present only while all required evidence is current. |
| last_joint_attempt | no | [HyperJointAttempt](#hyperjointattempt) or `null` |  |
| id | yes | `string` |  |
| source_input_id | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| start | yes | `integer` | minimum = 0 |
| end | yes | `integer` | minimum = 1 |
| text | yes | `string` |  |
| required | no | `boolean` | default = true |
| owner_task_id | yes | `(string \| null)` |  |
| participants | yes | [HyperRequirementParticipant](#hyperrequirementparticipant) array |  |
| state | yes | `"unassigned" \| "awaiting_workspace" \| "awaiting_evidence" \| "joint_evidence_required" \| "local_verified" \| "joint_verified" \| "evidence_stale" \| "review_required" \| "replaced"` |  |
| replacement_input_id | no | `(string \| null)` |  |
| replacement_input_revision | no | `integer` or `null` |  |
| evidence | no | [HyperRequirementEvidence](#hyperrequirementevidence) or `null` |  |

## `HyperRequirementEvidence`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| session_id | no | `(string \| null)` | Owning session resolved with the current reply, version, and verification snapshot.<br>default = null |
| summary_digest | no | `(string \| null)` | default = null |
| joint | no | [HyperJointAttempt](#hyperjointattempt) or `null` |  |
| task_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |
| snapshot_id | yes | `string` |  |
| snapshot_digest | yes | `string` |  |
| message_id | yes | `string` |  |
| message_version | yes | `integer` | minimum = 1 |
| message_digest | yes | `string` |  |
| check | yes | `string` |  |
| process_ids | yes | `Array<string>` |  |

## `HyperRequirementPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperRequirement](#hyperrequirement) array |  |
| next_cursor | yes | `(string \| null)` |  |

## `HyperRequirementParticipant`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| outcome | yes | `string` |  |
| task_id | yes | `(string \| null)` |  |
| workspace_id | yes | `(string \| null)` |  |
| workspace_name | yes | `(string \| null)` |  |

## `HyperRestoreDecision`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| restore_id | yes | `string` | minLength = 1 |
| review_digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| remaining_instruction | yes | `string` | minLength = 1 |
| task_id | no | `(string \| null)` | default = null |
| permission_level | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` | default = null |

## `HyperRestoreFile`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| path | yes | `string` |  |
| backup | yes | [HyperRestoreFileVersion](#hyperrestorefileversion) or `null` |  |
| last_known | yes | [HyperRestoreFileVersion](#hyperrestorefileversion) or `null` |  |
| current_state | no | `("matches" \| "changed" \| "missing" \| "unavailable" \| null)` | default = null |

## `HyperRestoreFilePage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperRestoreFile](#hyperrestorefile) array |  |
| next_cursor | no | `(string \| null)` | default = null |

## `HyperRestoreFileVersion`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| receipt_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |
| digest | yes | `(string \| null)` |  |

## `HyperRestoreReview`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| database_epoch | yes | `string` |  |
| restore_id | yes | `string` |  |
| restored_at | yes | `string` | format = "date-time" |
| review_digest | yes | `(string \| null)` |  |
| comparison | yes | `"matched" \| "original_unavailable" \| "different_lineage" \| "objective_unavailable" \| "legacy_report"` |  |
| eligibility | yes | `"new_instruction_allowed" \| "stopped" \| "history_unavailable" \| "execution_recorded" \| "unknown_effects" \| "workspace_changed" \| "scope_changed" \| "requires_reconciliation" \| "dependency_review_required" \| "partially_readmitted" \| "readmitted"` |  |
| backup_intent | yes | `("active" \| "paused" \| "stopped" \| null)` |  |
| last_known_intent | yes | `("active" \| "paused" \| "stopped" \| null)` |  |
| backup_input_revision | yes | `integer` or `null` |  |
| last_known_input_revision | yes | `integer` or `null` |  |
| task_count | yes | `integer` | minimum = 0 |
| items | no | [HyperRestoreTaskReview](#hyperrestoretaskreview) array |  |
| next_cursor | no | `(string \| null)` | default = null |

## `HyperRestoreTaskFacts`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| workspace_root | yes | `string` |  |
| workspace_binding | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| workspace_available | yes | `boolean` |  |
| outcome | yes | `string` |  |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| management_state | yes | `string` |  |
| dispatch_state | yes | `string` |  |
| closure | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| scope_digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| session_id | no | `(string \| null)` | default = null |
| run_id | no | `(string \| null)` | default = null |
| run_status | no | `(string \| null)` | default = null |
| generation | no | `integer` or `null` | default = null |
| run_count | yes | `integer` | minimum = 0 |
| succeeded_operations | yes | `integer` | minimum = 0 |
| unsettled_operations | yes | `integer` | minimum = 0 |
| unsettled_operation_id | no | `(string \| null)` | default = null |
| published_files | yes | `integer` | minimum = 0 |
| execution_recorded | yes | `boolean` |  |

## `HyperRestoreTaskReview`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| backup | yes | [HyperRestoreTaskFacts](#hyperrestoretaskfacts) or `null` |  |
| last_known | yes | [HyperRestoreTaskFacts](#hyperrestoretaskfacts) or `null` |  |
| reason | yes | `"new_instruction_allowed" \| "stopped" \| "history_unavailable" \| "execution_recorded" \| "unknown_effects" \| "workspace_changed" \| "scope_changed" \| "requires_reconciliation" \| "dependency_review_required" \| "partially_readmitted" \| "readmitted"` |  |
| file_count | no | `integer` | default = 0 · minimum = 0 |
| permission_ceiling | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` | default = null |
| continued_input_id | no | `(string \| null)` | default = null |

## `HyperResumeRequest`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| restore_review | no | [HyperRestoreDecision](#hyperrestoredecision) or `null` | default = null |

## `HyperReviewAdvice`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| summary | yes | `string` | minLength = 1 |
| next_steps | yes | `Array<string>` |  |
| source_numbers | yes | `Array<number>` | minItems = 1 |

## `HyperReviewJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| fallback | no | [HyperModelFallback](#hypermodelfallback) or `null` |  |
| memory_retrieval | no | [HyperMemoryRetrieval](#hypermemoryretrieval) or `null` |  |
| kind | no | `"hyper_review"` | default = "hyper_review" |
| objective_id | yes | `string` | minLength = 1 |
| review_id | yes | `string` | minLength = 1 |
| model_ref | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| usage | no | [Usage](#usage) |  |

## `HyperServiceExchange`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| sequence | yes | `integer` | minimum = 1 |
| method | yes | `"GET" \| "POST" \| "PUT" \| "PATCH"` |  |
| path_digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| request_digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| response_digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| status | yes | `integer` | minimum = 200 · maximum = 599 |
| started_step | yes | `integer` | minimum = 0 |
| settled_step | yes | `integer` | minimum = 0 |

## `HyperServiceVersion`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| handoff_id | yes | `string` |  |
| producer_task_id | yes | `string` |  |
| publication_id | yes | `string` |  |
| publication_version | yes | `integer` | minimum = 1 |
| digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| path | yes | `string` |  |
| receipt_id | yes | `string` |  |
| upstream | no | [HyperSourceVersion](#hypersourceversion) array |  |

## `HyperSettledWorkspace`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| status | yes | `"completed" \| "incomplete" \| "not_applicable" \| "failed" \| "cancelled" \| "unavailable"` |  |
| blocker | no | `(string \| null)` | default = null |
| result | no | [HyperProgressReportPreview](#hyperprogressreportpreview) or `null` | default = null |

## `HyperSourceAssignment`

Bind an exact passage of a user input to responsibility in this plan.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| input_revision | yes | `integer` | minimum = 1 |
| quote | yes | `string` | minLength = 1 |
| occurrence | no | `integer` or `null` |  |
| owner_index | yes | `integer` or `null` |  |
| participant_indices | yes | `Array<number>` |  |

## `HyperSourceVersion`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| handoff_id | yes | `string` |  |
| producer_task_id | yes | `string` |  |
| publication_id | yes | `string` |  |
| publication_version | yes | `integer` | minimum = 1 |
| digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| path | yes | `string` |  |

## `HyperState`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| coordinator_id | no | `"hyperagent"` | default = "hyperagent" |
| database_epoch | yes | `string` |  |
| dispatch_enabled | yes | `boolean` |  |
| enabled | no | `boolean` | default = true |
| max_active_work_items | no | `integer` | default = 5 · minimum = 1 |
| config_revision | yes | `integer` | minimum = 1 |
| coordinator_model_ref | yes | `(string \| null)` |  |
| effective_model_ref | yes | `(string \| null)` |  |
| model_source | yes | `"explicit" \| "user_default"` |  |
| model_status | yes | `"ready" \| "unconfigured" \| "unavailable"` |  |
| model_reason | no | `(string \| null)` |  |
| effective_from | no | `"next_accepted_coordination_job"` | default = "next_accepted_coordination_job" |
| startup_recovery | no | [StartupRecoveryProgress](#startuprecoveryprogress) or `null` | default = null |
| capacity | no | [HyperExecutionCapacity](#hyperexecutioncapacity) or `null` | Live on GET. Mutation replay can return a historical snapshot. |

## `HyperSynthesis`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| assessment_digest | no | `(string \| null)` | default = null |
| requirements | yes | `Array<string>` |  |
| status | yes | `"awaiting_evidence" \| "reviewing" \| "blocked" \| "verified"` |  |
| reason | no | `(string \| null)` | default = null |
| summary | no | `(string \| null)` | default = null |
| next_steps | no | `Array<string>` |  |
| citations | no | [SynthesisCitation](#synthesiscitation) array |  |
| workspace_assessments | no | [HyperSettledWorkspace](#hypersettledworkspace) array |  |

## `HyperTargetAnswer`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| text | yes | `string` | minLength = 1 |

## `HyperTargetLookup`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| resolution_id | yes | `string` | minLength = 1 |
| reference | yes | `string` | minLength = 1 |

## `HyperTargetPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperTargetResolution](#hypertargetresolution) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperTargetResolution`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source_input_revision | no | `integer` or `null` | Later original input that added this recipient to the existing plan. |
| id | yes | `string` |  |
| version | yes | `integer` | minimum = 1 |
| objective_id | yes | `string` |  |
| source_input_id | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| proposal_index | yes | `integer` | minimum = 0 |
| outcome | yes | `string` |  |
| workspace_reference | yes | `(string \| null)` |  |
| state | yes | `"needs_reference" \| "needs_choice" \| "registered"` |  |
| candidates | yes | [HyperWorkspaceSummary](#hyperworkspacesummary) array |  |
| workspace | yes | [HyperWorkspaceSummary](#hyperworkspacesummary) or `null` |  |
| basis | yes | `("id" \| "path" \| "alias" \| "user_choice" \| "native_task" \| "native_run" \| "existing_session" \| "binding" \| null)` |  |
| work_item_id | yes | `(string \| null)` |  |
| answer_text | yes | `(string \| null)` |  |
| existing_task_required | no | `boolean` | default = false |
| original_execution_ref | no | `(string \| null)` |  |
| instruction_received | no | `boolean` | default = false |
| adoption_run_id | no | `(string \| null)` |  |

## `HyperTaskAdoption`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| resolution_id | yes | `string` | minLength = 1 |
| run_id | yes | `string` | minLength = 1 |
| source_version | yes | `string` | minLength = 1 |

## `HyperTaskControlReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| task_id | yes | `string` |  |
| management_state | yes | `"managed" \| "detached" \| "source_retired"` |  |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| control_epoch | yes | `integer` | minimum = 1 |
| version | yes | `integer` | minimum = 1 |

## `HyperTaskControlRequest`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| objective_id | no | `(string \| null)` |  |
| session_id | no | `(string \| null)` |  |
| run_id | no | `(string \| null)` |  |

## `HyperTaskDetail`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| created_at | no | `(string \| null)` |  |
| browser_report | no | [BrowserReportReference](#browserreportreference) or `null` |  |
| priority | no | `"normal" \| "urgent"` | default = "normal" |
| dependency_revision | no | `integer` or `null` |  |
| id | yes | `string` |  |
| objective_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| outcome | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| state | yes | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused"` |  |
| ready_since | yes | `(string \| null)` |  |
| dependency_count | yes | `integer` | minimum = 0 |
| version | yes | `integer` | minimum = 1 |
| source_input_id | yes | `string` |  |
| requirement_id | yes | `string` |  |
| requested_settings | yes | [HyperExecutionPreferences](#hyperexecutionpreferences) |  |
| session_id | yes | `(string \| null)` |  |
| development_id | yes | `(string \| null)` |  |
| closure | yes | `string` |  |
| run_id | no | `(string \| null)` |  |
| dispatch_reason | no | `(string \| null)` |  |
| activity | yes | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused" \| "queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "verifying_checkpoint" \| "checking_startup" \| "preparing_workspace" \| "waiting_capacity" \| "resume_waiting_capacity" \| "approved_waiting_capacity" \| "resume_queued" \| "run_paused" \| "stopping" \| "execution_finished" \| "execution_failed" \| "session_unavailable"` |  |
| execution | no | [HyperTaskExecution](#hypertaskexecution) or `null` | default = null |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| objective_intent | yes | `"active" \| "paused" \| "stopped"` |  |
| management_state | yes | `"managed" \| "detached" \| "source_retired"` |  |
| control_epoch | yes | `integer` | minimum = 1 |
| run_permission | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| settings_revision | yes | `integer` | minimum = 1 |
| objective_control_epoch | yes | `integer` | minimum = 1 |
| current_model_ref | no | `(string \| null)` |  |
| current_reasoning_effort | no | `(string \| null)` |  |
| settings_source | no | `"original_instruction" \| "work_item"` | default = "original_instruction" |
| model_change_status | no | `("pending" \| "held" \| null)` |  |
| permission_ceiling | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |

## `HyperTaskEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"hyper.task.changed"` |  |
| payload | yes | [HyperTaskEventPayload](#hypertaskeventpayload) |  |

## `HyperTaskEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_id | no | `string` | Present when a published workspace result can change directory searches and recent work.<br>minLength = 1 |
| objective_id | yes | `string` | minLength = 1 |
| task_id | yes | `string` | minLength = 1 |
| source_version | yes | `integer` | minimum = 1 |
| generation | yes | `integer` | minimum = 1 |
| run_status | yes | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |

## `HyperTaskExecution`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default = null |
| has_unknown_operations | no | `boolean` | default = false |
| generation | yes | `integer` | minimum = 1 |
| run_status | yes | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |
| verification_strategy | no | `("standard" \| "goal" \| null)` | default = null |
| reason | no | `(string \| null)` | default = null |
| development_status | no | `("open" \| "active" \| "waiting" \| "paused" \| "completed" \| "cancelled" \| "recovery_required" \| null)` | default = null |
| checkpoint_id | no | `(string \| null)` | default = null |
| verification_snapshot_id | no | `(string \| null)` | default = null |
| checks | no | [HyperCheckSummary](#hyperchecksummary) array |  |
| delivery | no | [HyperDeliveryReference](#hyperdeliveryreference) or `null` | default = null |
| delivery_gap | no | `("missing_receipt" \| "unverified_answer" \| null)` | default = null |
| questions | no | [HyperPendingSubject](#hyperpendingsubject) array |  |
| approvals | no | [HyperPendingSubject](#hyperpendingsubject) array |  |

## `HyperTaskPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperTaskSummary](#hypertasksummary) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperTaskPriorityPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| objective_id | yes | `string` | minLength = 1 |
| priority | yes | `"normal" \| "urgent"` |  |

## `HyperTaskPriorityReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| task_id | yes | `string` |  |
| priority | yes | `"normal" \| "urgent"` |  |
| version | yes | `integer` | minimum = 1 |

## `HyperTaskSettingsPatch`

Additional properties `false` · Conditions allOf, anyOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| control_epoch | yes | `integer` | minimum = 1 |
| objective_control_epoch | yes | `integer` | minimum = 1 |
| expected_run_id | no | `(string \| null)` |  |
| model_ref | no | `(string \| null)` |  |
| reasoning_effort | no | `(string \| null)` |  |
| permission_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` |  |
| apply_mode | no | `"next_turn" \| "stop_then_restart"` | default = "next_turn" |

## `HyperTaskSettingsReceipt`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| task_title | no | `(string \| null)` |  |
| objective_id | yes | `string` |  |
| settings_revision | yes | `integer` | minimum = 1 |
| requested_settings | yes | [HyperExecutionPreferences](#hyperexecutionpreferences) |  |
| model_effect | yes | `"next_turn" \| "pending_restart" \| "unchanged"` |  |
| permission_effect | yes | `"next_tool" \| "next_run" \| "unchanged"` |  |
| run_id | no | `(string \| null)` |  |

## `HyperTaskSummary`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| created_at | no | `(string \| null)` |  |
| priority | no | `"normal" \| "urgent"` | default = "normal" |
| id | yes | `string` |  |
| objective_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| outcome | yes | `string` |  |
| input_revision | yes | `integer` | minimum = 1 |
| state | yes | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused"` |  |
| ready_since | yes | `(string \| null)` |  |
| dependency_count | yes | `integer` | minimum = 0 |
| version | yes | `integer` | minimum = 1 |
| activity | yes | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused" \| "queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "verifying_checkpoint" \| "checking_startup" \| "preparing_workspace" \| "waiting_capacity" \| "resume_waiting_capacity" \| "approved_waiting_capacity" \| "resume_queued" \| "run_paused" \| "stopping" \| "execution_finished" \| "execution_failed" \| "session_unavailable"` |  |

## `HyperUnreadMessages`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| objective_id | yes | `(string \| null)` |  |
| message_id | yes | `string` |  |
| revision | yes | `integer` | minimum = 1 |
| changed_at | yes | `string` | format = "date-time" |
| token | yes | `string` |  |

## `HyperWorkspaceActivity`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"report" \| "delivery"` |  |
| version | yes | `integer` | minimum = 1 |
| digest | yes | `string` |  |
| task_id | yes | `string` |  |
| objective_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |
| occurred_at | yes | `string` | format = "date-time" |
| summary | yes | `string` |  |

## `HyperWorkspaceActivityPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperWorkspaceActivity](#hyperworkspaceactivity) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperWorkspaceActivityRef`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"report" \| "delivery"` |  |
| version | yes | `integer` | minimum = 1 |
| digest | yes | `string` |  |
| task_id | yes | `string` |  |

## `HyperWorkspaceEvidence`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| joint | no | [HyperJointAttempt](#hyperjointattempt) or `null` | default = null |
| session_id | yes | `string` |  |
| task_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |
| snapshot_id | yes | `string` |  |
| snapshot_digest | yes | `string` |  |
| message_id | yes | `string` |  |
| message_version | yes | `integer` | minimum = 1 |
| message_digest | yes | `string` |  |
| check | yes | `string` |  |
| summary_digest | no | `(string \| null)` | default = null |
| process_ids | yes | `Array<string>` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |

## `HyperWorkspacePage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperWorkspaceSummary](#hyperworkspacesummary) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperWorkspacePolicy`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| intake | yes | `"inherit" \| "paused"` |  |
| workspace_id | yes | `string` |  |
| version | yes | `integer` | minimum = 1 |

## `HyperWorkspacePolicyPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 · maxLength = 256 |
| intake | yes | `"inherit" \| "paused"` |  |

## `HyperWorkspaceProfileReview`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| checked_state | no | `("unverified" \| "verified" \| "stale" \| "review_needed" \| "conflicting" \| null)` |  |
| workspace_id | yes | `string` |  |
| version | yes | `integer` | minimum = 1 |
| database_epoch | yes | `string` |  |
| description | yes | `string` |  |
| state | yes | `"unverified" \| "verified" \| "stale" \| "review_needed" \| "conflicting"` |  |
| verified_source | no | [HyperPurposeEvidence](#hyperpurposeevidence) or `null` |  |
| checked_at | no | `(string \| null)` |  |
| suggestions | yes | [HyperPurposeSuggestion](#hyperpurposesuggestion) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperWorkspaceRegistration`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 |
| source_input_id | yes | [Id](#id) |  |
| root_path | yes | `string` | minLength = 1 · maxLength = 32767 |
| base_path | no | `(string \| null)` |  |
| create_directory | no | `boolean` | default = false |

## `HyperWorkspaceRegistrationState`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| root_path | yes | `string` | minLength = 1 |
| status | yes | `"queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "succeeded"` |  |
| job_id | no | [Id](#id) or `null` |  |
| outcome | no | `("registered" \| "created" \| "reused" \| null)` |  |
| workspace_id | no | [Id](#id) or `null` |  |
| reason | no | `(string \| null)` |  |
| message | no | `(string \| null)` |  |

## `HyperWorkspaceReport`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_purpose | no | `(string \| null)` |  |
| id | yes | `string` |  |
| kind | yes | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | yes | `integer` | minimum = 1 |
| digest | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| task_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `integer` | minimum = 1 |
| summary | yes | `string` |  |
| created_at | yes | `string` | format = "date-time" |
| review_id | no | `(string \| null)` |  |

## `HyperWorkspaceReportPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [HyperWorkspaceReport](#hyperworkspacereport) array |  |
| next_cursor | no | `(string \| null)` |  |

## `HyperWorkspaceSummary`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| recent_match | no | [HyperWorkspaceActivityRef](#hyperworkspaceactivityref) or `null` |  |
| description | no | `string` | default = "" |
| aliases | no | `Array<string>` |  |
| binding_revision | no | `integer` or `null` |  |
| location_epoch | no | `integer` | default = 1 · minimum = 1 |
| id | yes | `string` |  |
| version | yes | `integer` | minimum = 1 |
| name | yes | `string` |  |
| root_path | yes | `string` |  |

</details>

<a id="group-i"></a>

<details>
<summary>I · 19</summary>

## `Id`

Opaque identifier. Clients must not derive filesystem paths from it.

Type `string`

## `ImportPlanCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source_ref | yes | [SourceReference](#sourcereference) |  |
| write_scope | yes | [WriteScope](#writescope) |  |
| conflict_policy | no | `"reject" \| "rename"` | default = "reject" |

## `IndexRebuild`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| index_name | yes | `"memory_keyword" \| "memory_semantic"` |  |
| scope | no | `"user" \| "workspace"` | default = "user" |
| workspace_id | no | `(string \| null)` | default = null |

## `IndexRebuildCancel`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_version | yes | `integer` | minimum = 1 |

## `IndexRebuildJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | no | `"index_rebuild"` | default = "index_rebuild" |
| index_name | yes | `"memory_keyword" \| "memory_semantic"` |  |
| items_indexed | yes | `integer` | minimum = 0 |
| items_skipped | no | `integer` | default = 0 · minimum = 0 |
| scope | no | `"user" \| "workspace"` | default = "user" |
| workspace_id | no | `(string \| null)` | default = null |
| usage | no | [Usage](#usage) |  |
| diagnostics | no | [Diagnostic](#diagnostic) array |  |

## `InputBlock`

Type [InputTextBlock](#inputtextblock) or [InputImageBlock](#inputimageblock)

## `InputImageBlock`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| type | yes | `"image"` |  |
| artifact_id | yes | [Id](#id) |  |
| detail | no | `"auto" \| "low" \| "high"` | default = "auto" |

## `InputProgressEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"input.accepted" \| "input.applied"` |  |
| payload | yes | [InputProgressEventPayload](#inputprogresseventpayload) |  |

## `InputProgressEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| input_id | yes | [Id](#id) |  |
| status | yes | `"pending" \| "applied" \| "rejected" \| "superseded"` |  |
| applied_generation | yes | `integer` or `null` |  |

## `InputRequestEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"input.request"` |  |
| payload | yes | [InputRequestEventPayload](#inputrequesteventpayload) |  |

## `InputRequestEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| question_id | yes | [Id](#id) |  |
| prompt | yes | `string` |  |
| input_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| reason | yes | `string` |  |

## `InputTextBlock`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| type | yes | `"text"` |  |
| text | yes | `string` | minLength = 1 |

## `InstallationExecute`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| plan_digest | yes | [Digest](#digest) |  |
| expected_version | yes | `integer` | minimum = 1 |

## `InstallationJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"installation"` |  |
| resource_kind | yes | `"skill" \| "plugin"` |  |
| installed_resource_id | yes | [Id](#id) |  |
| environment_id | yes | [Id](#id) or `null` |  |

## `InstallationPlan`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| kind | yes | `"skill" \| "plugin"` |  |
| source_ref | yes | [SourceReference](#sourcereference) |  |
| digest | yes | [Digest](#digest) |  |
| write_scope | yes | [WriteScope](#writescope) |  |
| components | yes | [ResourceSource](#resourcesource) array |  |
| dependencies | yes | `Array<string>` |  |
| permissions | yes | `Array<string>` |  |
| approval_ids | yes | [Id](#id) array |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |
| expires_at | yes | `string` | format = "date-time" |
| status | yes | `"ready" \| "awaiting_approval" \| "approved" \| "executing" \| "completed" \| "failed" \| "expired"` |  |
| job_id | no | [Id](#id) or `null` |  |
| archive_artifact_id | no | [Id](#id) or `null` |  |

## `InstallationSettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| max_files | no | `integer` | default = 10000 · minimum = 1 |
| max_file_bytes | no | `integer` | default = 8388608 · minimum = 1 |
| max_package_bytes | no | `integer` | default = 67108864 · minimum = 1 |
| max_archive_bytes | no | `integer` | default = 67108864 · minimum = 1 |
| source_timeout_seconds | no | `integer` | default = 120 · minimum = 1 |
| install_timeout_seconds | no | `integer` | default = 600 · minimum = 1 |
| plan_ttl_seconds | no | `integer` | default = 1800 · minimum = 1 |

## `IntentDecision`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| acceptance_outcomes | no | [UserOutcome](#useroutcome) array | User-visible acceptance outcomes selected before implementation. Older saved decisions may omit this field.<br>maxItems = 16 |
| intent | yes | `"code_change" \| "question" \| "debug" \| "research"` |  |
| complexity | yes | `"simple" \| "moderate" \| "complex"` |  |
| estimated_files | yes | `integer` | minimum = 0 · maximum = 100000 |
| needs_verification | yes | `boolean` | Whether the requested work needs additional post-execution acceptance. Read-only inspection, explanation or evidence gathering is the primary work itself; delegating that work does not by itself require a second review. |
| independent_verification | no | `boolean` | Whether the user or project explicitly requires a separate independent acceptance review after the primary work. Asking a child to perform the primary read-only analysis is not itself an additional independent acceptance requirement.<br>default = false |
| verification_risks | no | `Array<"permissions" \| "credentials" \| "isolation" \| "data_integrity" \| "recovery" \| "destructive_effects">` | Requested sensitive behavior changes that strengthen verification requirements.<br>default = [] |
| reason | yes | `string` | minLength = 1 · maxLength = 2048 |

## `Invocation`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | minLength = 1 |
| version | no | `integer` | default = 1 · minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| run_id | yes | `string` | minLength = 1 |
| parent_id | no | `(string \| null)` | default = null |
| kind | yes | `"main_agent" \| "subagent" \| "command_check" \| "workflow"` |  |
| agent_ref | no | `(string \| null)` | default = null |
| task_id | no | `(string \| null)` | default = null |
| title | no | `(string \| null)` | default = null |
| depth | no | `integer` | default = 0 · minimum = 0 |
| generation | yes | `integer` | minimum = 1 |
| status | no | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` | default = "running" |
| model_ref | no | `(string \| null)` | default = null |
| summary | no | `(string \| null)` | default = null |
| structured_result | no | Map to [JsonValue](#jsonvalue) or `null` | default = null |
| artifact_ids | no | `Array<string>` |  |
| usage | no | [Usage](#usage) |  |
| debug_capabilities | no | `Array<"events" \| "context" \| "state" \| "node_breakpoints">` |  |
| input_snapshot_id | no | `(string \| null)` | default = null |
| output_snapshot_id | no | `(string \| null)` | default = null |
| output_integrated | no | `boolean` | default = false |
| phases | no | [PhaseSummary](#phasesummary) array |  |

## `InvocationPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Invocation](#invocation) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

</details>

<a id="group-j"></a>

<details>
<summary>J · 11</summary>

## `Job`

Additional properties `true` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| kind | yes | `"workspace_import" \| "workspace_registration" \| "workspace_export" \| "fork" \| "export" \| "share" \| "installation" \| "git" \| "memory_extraction" \| "mcp_connection" \| "index_rebuild" \| "provider_test" \| "model_discovery" \| "workflow_conversion" \| "working_copy" \| "changeset" \| "approval_continuation" \| "hyper_coordination" \| "hyper_conversation" \| "hyper_review" \| "hyper_experience" \| "session_title" \| "session_delete"` |  |
| status | yes | [JobStatus](#jobstatus) |  |
| run_id | no | [Id](#id) or `null` |  |
| attempts | yes | `integer` | minimum = 0 |
| result | yes | [JobResult](#jobresult) or `null` |  |
| artifact_ids | yes | [Id](#id) array |  |
| approval_ids | yes | [Id](#id) array |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `JobAccepted`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| job_id | yes | [Id](#id) |  |
| status | yes | `"queued" \| "running" \| "waiting_approval"` |  |
| operation_id | no | [Id](#id) or `null` |  |
| links | yes | `{ [key: string]: string }` |  |

## `JobEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"job.status"` |  |
| payload | yes | [JobEventPayload](#jobeventpayload) |  |

## `JobEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| job_id | yes | [Id](#id) |  |
| kind | no | `string` | Job kind at the recorded version. Older events may omit this field.<br>minLength = 1 |
| attempts | no | `integer` | minimum = 0 |
| updated_at | no | `string` | format = "date-time" |
| working_copy_id | no | [Id](#id) |  |
| version | yes | `integer` | minimum = 1 |
| status | yes | [JobStatus](#jobstatus) |  |
| result_url | no | `(string \| null)` |  |

## `JobPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Job](#job) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `JobResult`

Type [ApprovalContinuationJobResult](#approvalcontinuationjobresult) or [HyperCoordinationJobResult](#hypercoordinationjobresult) or [HyperConversationJobResult](#hyperconversationjobresult) or [HyperReviewJobResult](#hyperreviewjobresult) or [HyperExperienceJobResult](#hyperexperiencejobresult) or [SessionTitleJobResult](#sessiontitlejobresult) or [McpConnectionJobResult](#mcpconnectionjobresult) or [WorkspaceImportJobResult](#workspaceimportjobresult) or [WorkspaceRegistrationJobResult](#workspaceregistrationjobresult) or [WorkspaceExportJobResult](#workspaceexportjobresult) or [ForkJobResult](#forkjobresult) or [ExportJobResult](#exportjobresult) or [ShareJobResult](#sharejobresult) or [InstallationJobResult](#installationjobresult) or [GitJobResult](#gitjobresult) or [MemoryExtractionJobResult](#memoryextractionjobresult) or [IndexRebuildJobResult](#indexrebuildjobresult) or [ProviderTestJobResult](#providertestjobresult) or [ModelDiscoveryJobResult](#modeldiscoveryjobresult) or [WorkflowConversionJobResult](#workflowconversionjobresult) or [WorkingCopyJobResult](#workingcopyjobresult) or [ChangeSetJobResult](#changesetjobresult) or [SessionDeleteJobResult](#sessiondeletejobresult)

## `JobResume`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_version | yes | `integer` | minimum = 1 |

## `JobStatus`

Type `"queued" \| "running" \| "cancelling" \| "waiting_approval" \| "succeeded" \| "failed" \| "cancelled" \| "recovery_required"`

## `JsonObject`

Application-defined JSON object; not an escape from the enclosing request schema.

Type Map to [JsonValue](#jsonvalue)

## `JsonSchemaDocument`

Restricted JSON Schema 2020-12. Only local $ref is permitted; the service validates the allowed vocabulary.

Type Map to [JsonValue](#jsonvalue)

## `JsonValue`

Application-defined finite JSON value. Unknown tool fields are allowed only inside explicitly dynamic values.

Type `unknown`

</details>

<a id="group-k"></a>

<details>
<summary>K · 2</summary>

## `KalibrOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| goal | yes | `string` | minLength = 1 |
| tenant_id | yes | `string` | minLength = 1 |
| paths | yes | `{ [key: string]: string }` |  |

## `KeyringCredentialCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source | yes | `"system_keyring"` |  |
| kind | yes | [CredentialKind](#credentialkind) |  |
| write_scope | yes | [WriteScope](#writescope) |  |
| label | no | `string` |  |
| secret | yes | `(string \| Schemas["OAuthTokenValue"])` | writeOnly = true |

</details>

<a id="group-l"></a>

<details>
<summary>L · 2</summary>

## `Limits`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| concurrent_runs | no | `integer` | Concurrent run workers per service process. Additional runs remain in the durable queue.<br>default = 5 · minimum = 1 |
| subagents_per_run | no | `integer` | default = 5 · minimum = 1 |
| concurrent_model_requests | no | `integer` | default = 10 · minimum = 1 |
| tool_timeout_seconds | no | `integer` | default = 120 · minimum = 1 |
| event_retention_days | no | `integer` | default = 7 · minimum = 1 |
| checkpoints_per_thread | no | `integer` | default = 100 · minimum = 1 |
| database_backups | no | `integer` | default = 5 · minimum = 1 |

## `Loop`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | [Id](#id) |  |
| counter | yes | `string` | minLength = 1 |
| entry | yes | `string` | minLength = 1 |
| back_edge | yes | [Edge](#edge) |  |
| initial | no | `0` | default = 0 |
| max_iterations | yes | `integer` | minimum = 1 |
| on_exhausted | no | `"pause"` | default = "pause" |

</details>

<a id="group-m"></a>

<details>
<summary>M · 51</summary>

## `McpAuthConfig`

Type `({ "type": "none" } \| { "type": "bearer"; "credential_ref": Schemas["Id"] } \| { "type": "oauth2"; "credential_ref"?: (Schemas["Id"] \| null); "scopes"?: Array<string>; "client_id"?: string; "authorization_url"?: string; "token_url"?: string; "pkce"?: true })`

## `McpConnection`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| server_id | yes | [Id](#id) |  |
| session_id | yes | [Id](#id) |  |
| execution_context | yes | [ExecutionContext](#executioncontext) |  |
| status | yes | `"disconnected" \| "connecting" \| "ready" \| "idle" \| "failed" \| "closing"` |  |
| protocol_version | no | `(string \| null)` |  |
| job_id | no | [Id](#id) or `null` | Durable startup job, including connection approval and result reconciliation. |
| last_error | no | [Diagnostic](#diagnostic) or `null` |  |

## `McpConnectionConfig`

Type [StdioConnectionConfig](#stdioconnectionconfig) or [HttpConnectionConfig](#httpconnectionconfig)

## `McpConnectionCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| session_id | yes | [Id](#id) |  |
| execution_context | yes | [ExecutionContext](#executioncontext) |  |

## `McpConnectionJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"mcp_connection"` |  |
| connection_id | yes | [Id](#id) |  |
| status | yes | `"ready" \| "disconnected"` | A reconciled historical startup can finish disconnected without repeating it. |

## `McpConnectionPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [McpConnection](#mcpconnection) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `McpServer`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| name | yes | `string` |  |
| description | no | `string` |  |
| connection | yes | [McpConnectionConfig](#mcpconnectionconfig) |  |
| source | yes | [ResourceSource](#resourcesource) |  |
| enabled | yes | `boolean` |  |
| authorization_status | yes | `"not_required" \| "required" \| "pending" \| "authorized" \| "failed"` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `McpServerCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | yes | `string` | minLength = 1 |
| description | no | `string` |  |
| connection | yes | [McpConnectionConfig](#mcpconnectionconfig) |  |
| write_scope | yes | [WriteScope](#writescope) |  |
| enabled | no | `boolean` | default = false |

## `McpServerPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [McpServer](#mcpserver) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `McpServerPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | no | `string` | minLength = 1 |
| description | no | `string` |  |
| connection | no | [McpConnectionConfig](#mcpconnectionconfig) |  |
| enabled | no | `boolean` |  |

## `McpStatusEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"mcp.status"` |  |
| payload | yes | [McpStatusEventPayload](#mcpstatuseventpayload) |  |

## `McpStatusEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| server_id | yes | [Id](#id) |  |
| authorization_id | no | [Id](#id) |  |
| tool_id | no | [Id](#id) |  |
| connection_id | no | [Id](#id) or `null` |  |
| version | yes | `integer` | minimum = 1 |
| status | yes | `string` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `McpTool`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| server_id | yes | [Id](#id) |  |
| name | yes | `string` |  |
| qualified_name | yes | `string` |  |
| description | no | `string` |  |
| input_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | no | [JsonSchemaDocument](#jsonschemadocument) or `null` |  |
| enabled | yes | `boolean` |  |
| catalog_digest | yes | [Digest](#digest) |  |
| catalog_approved | yes | `boolean` |  |
| annotations | no | [JsonObject](#jsonobject) |  |

## `McpToolNode`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| type | yes | `"mcp_tool"` |  |
| input_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | yes | Map to [Binding](#binding) |  |
| permission | no | [Permission](#permission) |  |
| timeout_seconds | no | `integer` | minimum = 1 |
| on_error | no | [ErrorPolicy](#errorpolicy) |  |
| state_writes | no | [JsonObject](#jsonobject) |  |
| server_ref | yes | `string` | minLength = 1 |
| tool_name | yes | `string` | minLength = 1 |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |

## `McpToolPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [McpTool](#mcptool) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `McpToolPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| enabled | yes | `boolean` |  |
| catalog_digest | yes | [Digest](#digest) |  |

## `Memory`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| scope | yes | `"user" \| "workspace"` |  |
| scope_id | yes | [Id](#id) |  |
| content | yes | `string` |  |
| category | yes | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| confidence | yes | `number` | minimum = 0 · maximum = 1 |
| source_ids | yes | [Id](#id) array |  |
| source_digest | no | [Digest](#digest) or `null` |  |
| never_forget | yes | `boolean` |  |
| status | yes | `"active" \| "superseded" \| "expired"` |  |
| supersedes | no | [Id](#id) or `null` |  |

## `MemoryCreate`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| scope | no | `"user" \| "workspace"` |  |
| workspace_id | no | [Id](#id) or `null` |  |
| session_id | no | [Id](#id) or `null` |  |
| content | yes | `string` | minLength = 1 |
| category | yes | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| never_forget | no | `boolean` | default = false |

## `MemoryEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) or `null` |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` or `null` |  |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"memory.changed"` |  |
| payload | yes | [MemoryEventPayload](#memoryeventpayload) |  |

## `MemoryEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| memory_id | yes | [Id](#id) |  |
| version | yes | `integer` | minimum = 1 |
| action | yes | `"created" \| "updated" \| "deleted"` |  |
| namespace | no | `"coordination"` |  |

## `MemoryExtractionJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"memory_extraction"` |  |
| memory_ids | yes | [Id](#id) array |  |
| source_digest | yes | [Digest](#digest) |  |
| usage | no | [Usage](#usage) |  |
| diagnostics | no | [Diagnostic](#diagnostic) array |  |

## `MemoryPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Memory](#memory) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `MemoryPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| content | no | `string` | minLength = 1 |
| category | no | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| never_forget | no | `boolean` |  |
| status | no | `"active" \| "superseded" \| "expired"` |  |

## `MemorySearch`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| query | yes | `string` | minLength = 1 |
| scope | yes | `"user" \| "workspace"` |  |
| workspace_id | no | [Id](#id) or `null` |  |
| mode | no | `"auto" \| "keyword" \| "semantic"` | default = "auto" |
| limit | no | `integer` | default = 5 · minimum = 1 · maximum = 100 |

## `MemorySearchResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| mode | yes | `"keyword" \| "semantic"` |  |
| items | yes | `Array<{ "memory": Schemas["Memory"]; "score": (number \| null); [key: string]: unknown }>` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |
| usage | no | [Usage](#usage) |  |

## `MemorySettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| automatic_extraction | no | `boolean` | default = false |
| extraction_model_ref | no | `(string \| null)` |  |
| top_k | no | `integer` | default = 5 · minimum = 1 |
| retrieval_enabled | no | `boolean` | default = true |
| embedding_provider_ref | no | `(string \| null)` | Service-level reference to an enabled user provider with an embedding profile.<br>default = null |

## `Message`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| session_id | yes | [Id](#id) |  |
| turn_id | no | [Id](#id) or `null` |  |
| invocation_id | no | [Id](#id) or `null` |  |
| attempt_id | no | [Id](#id) or `null` |  |
| role | yes | `"user" \| "assistant" \| "tool" \| "system" \| "coordinator"` |  |
| agent_name | no | `(string \| null)` |  |
| content_blocks | yes | [ContentBlock](#contentblock) array |  |
| status | yes | `"streaming" \| "completed" \| "failed" \| "superseded"` |  |
| source_ids | no | [Id](#id) array |  |
| content_digest | yes | [Digest](#digest) |  |

## `MessageCompletedEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"message.completed"` |  |
| payload | yes | [MessageCompletedEventPayload](#messagecompletedeventpayload) |  |

## `MessageCompletedEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| message_id | yes | [Id](#id) |  |
| block_id | no | [Id](#id) |  |
| content_digest | yes | [Digest](#digest) |  |
| message_url | yes | `string` | format = "uri-reference" |

## `MessageDeltaEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"message.delta" \| "reasoning.delta"` |  |
| payload | yes | [MessageDeltaEventPayload](#messagedeltaeventpayload) |  |

## `MessageDeltaEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| message_id | yes | [Id](#id) |  |
| block_id | yes | [Id](#id) |  |
| delta_index | yes | `integer` | minimum = 0 |
| text | yes | `string` |  |

## `MessageFailedEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"message.failed"` |  |
| payload | yes | [MessageFailedEventPayload](#messagefailedeventpayload) |  |

## `MessageFailedEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| message_id | yes | [Id](#id) |  |
| error | yes | [Diagnostic](#diagnostic) |  |
| effective_attempt_id | no | [Id](#id) or `null` |  |

## `MessageHit`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| message | yes | [Message](#message) |  |
| snippet | yes | `string` |  |
| score | no | `(number \| null)` |  |

## `MessageHitPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [MessageHit](#messagehit) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `MessagePage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Message](#message) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `ModelActivity`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| state | yes | `"waiting" \| "receiving" \| "retrying"` |  |
| invocation_id | yes | `string` |  |
| attempt_id | no | `(string \| null)` | default = null |
| retry_attempt | no | `integer` | default = 0 · minimum = 0 |
| max_retries | no | `integer` | default = 0 · minimum = 0 |
| reason | no | `("timeout" \| "connection" \| "service_unavailable" \| "rate_limited" \| "transient_error" \| null)` | default = null |

## `ModelDiscover`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|

## `ModelDiscoveryJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"model_discovery"` |  |
| provider_id | yes | [Id](#id) |  |
| models | yes | [DiscoveredModel](#discoveredmodel) array |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `ModelMetadataSource`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"provider" \| "sdk"` |  |
| label | yes | `string` | minLength = 1 |
| version | no | `(string \| null)` | default = null |
| fields | yes | `Array<string>` |  |

## `ModelOutputPerformance`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| duration_ms | yes | `number` | minimum = 0 |
| first_output_ms | no | `(number \| null)` | default = null |
| first_text_ms | no | `(number \| null)` | default = null |
| output_tokens | no | `integer` or `null` | default = null |
| observed_output_tokens | no | `integer` | default = 0 · minimum = 0 |
| source | yes | `"provider" \| "local_estimate" \| "unavailable"` |  |

## `ModelPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | `Array<(Schemas["ModelProfile"] \| Schemas["DiscoveredModel"])>` |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `ModelProfile`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | yes | `string` | minLength = 1 |
| context_window_tokens | yes | `integer` | Declared context capacity; context_window_kind specifies shared input/output or independent input.<br>minimum = 1 |
| context_window_kind | no | `"shared" \| "input"` | Unknown capabilities use conservative shared-window semantics.<br>default = "shared" |
| max_output_tokens | yes | `integer` | Maximum output tokens supported by the model for a single request.<br>minimum = 1 |
| vision | yes | `boolean` | User-declared image input capability; overrides static integration metadata. |
| tool_calling | yes | `boolean` |  |
| structured_output | yes | `boolean` |  |
| reasoning | no | `boolean` | User-declared reasoning capability. Required to enable effort settings.<br>default = false |
| reasoning_effort | no | `(string \| null)` | Requested effort for this model; omission uses the provider default.<br>default = null |
| reasoning_effort_levels | no | `Array<string>` | User-declared supported levels. Empty means unknown, not unsupported.<br>default = [] · uniqueItems = true |
| image_media_types | no | `Array<string>` |  |
| capability_source | no | `"declared" \| "discovered" \| "tested"` |  |

## `ModuleCheckRecord`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| scope_id | yes | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| fingerprint | yes | `string` | minLength = 1 · maxLength = 512 |
| snapshot | yes | `{ [key: string]: unknown }` |  |
| module_versions | yes | `{ [key: string]: unknown }` |  |
| status | no | `"queued" \| "passed" \| "failed" \| "blocked" \| "stale"` | default = "queued" |
| task_id | no | `(string \| null)` |  |
| observed_task_revision | no | `integer` | default = 0 · minimum = 0 |
| run_id | yes | `string` | minLength = 1 · maxLength = 512 |
| report | no | [VerificationReport](#verificationreport) or `null` |  |
| receipts | no | `Array<{ [key: string]: unknown }>` | maxItems = 256 |
| attempts | no | `integer` | default = 0 · minimum = 0 |
| recovery_context_digest | no | `(string \| null)` |  |
| retained_process_ids | no | `Array<string>` | maxItems = 256 |
| policy_blocked | no | `boolean` | default = false |

## `ModuleDelivery`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| module_id | yes | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| version | yes | `integer` | minimum = 1 |
| snapshot | yes | `{ [key: string]: unknown }` |  |
| dependency_versions | no | `{ [key: string]: unknown }` |  |
| status | no | `"delivered" \| "accepted" \| "stale"` | default = "delivered" |
| summary | yes | `string` | minLength = 1 · maxLength = 32768 |
| publication_key | yes | `string` | minLength = 1 · maxLength = 512 |
| owner_epoch | no | `integer` or `null` |  |

## `ModulePipelinePlan`

An approved plan proposes ownership; it never grants filesystem permissions.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| design_summary | yes | `string` | minLength = 1 · maxLength = 4096 |
| requirements | yes | `{ [key: string]: unknown }` | Stable requirement IDs mapped to observable acceptance criteria. Link every ID explicitly through scopes.requirement_ids on enabled, required checks. |
| modules | yes | [ModulePlan](#moduleplan) array | minItems = 1 · maxItems = 64 |
| relationships | no | [ModuleRelationship](#modulerelationship) array | Runtime call/data/shared-state contracts, separate from development ordering. Link each ID through scopes.relationship_ids on a required group or overall check.<br>maxItems = 128 |
| scopes | no | [ModuleVerificationScope](#moduleverificationscope) array | Declare only the checks needed for the actual change. Coverage may be admitted incrementally; missing module, requirement and relationship coverage stays pending and blocks final acceptance. Enabled, required checks can cover multiple modules; no fixed combination of local, group and overall checks is mandatory. Relationship coverage requires a group or overall check with both endpoints.<br>maxItems = 128 |
| non_goals | no | `Array<string>` | maxItems = 64 |

## `ModulePipelineState`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| plan | yes | [ModulePipelinePlan](#modulepipelineplan) |  |
| revision | no | `integer` | default = 1 · minimum = 1 |
| baseline_snapshot | yes | `{ [key: string]: unknown }` |  |
| owners | no | `{ [key: string]: unknown }` |  |
| deliveries | no | `{ [key: string]: unknown }` |  |
| publication_receipts | no | Map to [ModuleDelivery](#moduledelivery) |  |
| checks | no | `{ [key: string]: unknown }` |  |
| repair_limit | no | `integer` or `null` | default = 3 |
| repair_batches | no | [ModuleRepairBatch](#modulerepairbatch) array |  |
| repair_requests | no | `{ [key: string]: string }` |  |

## `ModulePlan`

A delivery unit; owner_key binds to a persistent task separately from this ID.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Stable delivery-unit ID referenced by scopes and depends_on.<br>pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| owner_key | yes | `string` | Stable original file owner; use 'main' for the main agent. Bind a developer with the same start_agent_task.owner_key. Revisions and repairs cannot reassign its files.<br>pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| objective | yes | `string` | minLength = 1 · maxLength = 4096 |
| files | yes | `Array<string>` | Exact workspace-relative files owned by this module, including any tests it creates. Use '/' separators; no '.', directories, globs, absolute paths or .git. Different owners cannot overlap. Declaring files does not grant filesystem permission.<br>minItems = 1 · maxItems = 256 |
| acceptance_criteria | yes | `Array<string>` | minItems = 1 · maxItems = 64 |
| depends_on | no | `Array<string>` | Module IDs whose actual accepted output is needed before this module starts. Must be acyclic. Runtime calls or a shared stable interface alone are not serial dependencies.<br>maxItems = 64 |
| dependency_notes | no | `string` | Required when depends_on is nonempty: explain the prerequisite output and release condition.<br>default = "" · maxLength = 4096 |
| interface_contract | no | `string` | Concrete shared inputs, outputs and call/data contracts needed for independent work.<br>default = "" · maxLength = 4096 |
| parallel_notes | yes | `string` | Explain which work can proceed in parallel and what must wait; avoid speculative module splitting.<br>minLength = 1 · maxLength = 4096 |

## `ModuleRelationship`

Runtime interactions are separate from implementation ordering and may cycle.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| source | yes | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| target | yes | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| kind | yes | `"call" \| "data" \| "shared_state"` |  |
| contract | yes | `string` | minLength = 1 · maxLength = 4096 |

## `ModuleRepairBatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | minLength = 1 · maxLength = 512 |
| module_ids | yes | `Array<string>` | minItems = 1 · maxItems = 64 |
| scope_ids | yes | `Array<string>` | minItems = 1 · maxItems = 128 |
| feedback | yes | `string` | minLength = 1 · maxLength = 32768 |
| dispatched | no | `Array<string>` | maxItems = 64 |
| fingerprint | yes | `string` | minLength = 1 · maxLength = 512 |
| issue_fingerprint | no | `(string \| null)` |  |
| check_fingerprints | no | `{ [key: string]: unknown }` |  |
| remaining_criteria | no | `(Array<string> \| null)` | default = null |
| strategy_adjustment | no | `boolean` | default = false |

## `ModuleVerificationScope`

One check of a fixed module combination, never proof of its own input closure.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| level | yes | `"module" \| "group" \| "overall"` |  |
| module_ids | yes | `Array<string>` | Checked module IDs: exactly one for module, at least two for group, all modules for required overall checks. Their files and required accepted inputs are included automatically.<br>minItems = 1 · maxItems = 64 |
| requirement_ids | no | `Array<string>` | Explicit keys from plan.requirements verified by this check. Every requirement must appear on at least one enabled, required check; instructions alone do not establish coverage.<br>maxItems = 64 |
| relationship_ids | no | `Array<string>` | Explicit plan.relationships IDs tested together. Every relationship needs an enabled, required group or overall check containing both endpoint modules.<br>maxItems = 64 |
| input_paths | no | `Array<string>` | Additional exact workspace-relative files needed by this check. module_ids already includes module files; omit or use [] if no extra files are needed. Unlike run_shell.input_paths, '.' is forbidden, as are directories and globs. Use '/' separators. Other modules' files require accepted deliveries and may add serial prerequisites; unowned test/config files must be available in the permitted frozen view. Never grants access.<br>maxItems = 1024 |
| check | yes | [VerificationCheck](#verificationcheck) |  |

</details>

<a id="group-n"></a>

<details>
<summary>N · 1</summary>

## `NetworkTarget`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| host | yes | `string` | Exact DNS hostname or IP address. URLs and wildcards are rejected; hostnames are normalized before review.<br>minLength = 1 · maxLength = 253 |
| port | yes | `integer` | minimum = 1 · maximum = 65535 |
| allow_private | no | `boolean` | Explicitly allow private or loopback addresses for this destination; isolated shell requests require one-off high-risk review.<br>default = false |

</details>

<a id="group-o"></a>

<details>
<summary>O · 8</summary>

## `OAuthCallbackResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| authorization_id | yes | [Id](#id) |  |
| status | yes | `"authorized" \| "denied" \| "failed"` |  |
| message | yes | `string` |  |

## `OAuthTokenValue`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| access_token | yes | `string` | minLength = 1 · writeOnly = true |
| refresh_token | no | `string` | minLength = 1 · writeOnly = true |
| expires_at | no | `string` | An explicit timezone is required. Omit when unknown; null and numeric timestamps are rejected.<br>format = "date-time" |
| scopes | no | `Array<string>` |  |

## `OCIOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| compartment_id | yes | `string` | minLength = 1 |
| dialect | no | `"generic" \| "cohere" \| "google" \| "openai" \| "meta"` | default = "generic" |
| auth_mode | no | `"api_key" \| "security_token" \| "profile"` | default = "api_key" |
| config_file | no | `(string \| null)` | default = null |
| profile | no | `string` | default = "DEFAULT" · minLength = 1 |

## `Operation`

Additional properties `true` · Conditions oneOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| invocation_id | no | [Id](#id) or `null` |  |
| generation | no | `integer` or `null` |  |
| action_digest | yes | [Digest](#digest) |  |
| normalized_action | yes | [JsonObject](#jsonobject) |  |
| target | yes | [JsonObject](#jsonobject) |  |
| execution_context | yes | [ExecutionContext](#executioncontext) |  |
| status | yes | `"not_started" \| "running" \| "succeeded" \| "failed" \| "unknown"` |  |
| result | no | [JsonValue](#jsonvalue) |  |
| edited_from_approval_id | no | `string` or `null` | The superseded approval whose edited arguments produced this operation. |
| permission_epoch | no | `integer` | default = 0 · minimum = 0 |

## `OperationPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Operation](#operation) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `OperationResolution`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | no | `string` or `null` | Check the supplied database generation before evidence preparation, replay and commit.<br>default = null · minLength = 1 |
| expected_version | yes | `integer` | minimum = 1 |
| action_digest | yes | [Digest](#digest) |  |
| outcome | yes | `"confirmed_succeeded" \| "confirmed_not_executed" \| "abort"` |  |
| evidence_artifact_ids | yes | [Id](#id) array | minItems = 1 |
| result | no | [JsonValue](#jsonvalue) | For confirmed_succeeded on a Gist or Git job operation, a matching ShareJobResult or GitJobResult is required. The receipt must match the frozen preview visibility or Git operation, branch and expected resulting head. Invalid receipts return 422 without changing the unknown operation. MCP tool results require artifact_id referencing a valid native ToolMessage named for the operation's tool_id. MCP rounds also require a boolean input_required and an artifact containing CallToolResult or supported InputRequiredResult elicitations. SDK field names and protocol aliases are accepted. State-only continuation, sampling and roots results are unsupported by the selected adapter. Referenced bytes are verified and known tool origins must belong to this operation. Result artifacts are retained alongside evidence. Reviewed-change apply operations require exactly file_id, status=applied and after_state matching the frozen ChangeFile, including JSON value types. Managed processes accept null as an explicit unknown observation; otherwise process_id, exit_code, termination_reason, stdout_artifact_id and stderr_artifact_id are required. Exit codes are integers or null, and output references are artifact identifiers or null. Optional snapshot identifiers must match the frozen command and identify retained snapshots owned by this operation and working-copy workspace, with a verified manifest artifact and every file's bytes. Missing references may be omitted independently; supplied references never silently degrade. Supplied outputs must be readable and verified. Known process outputs must be complete and match the process and stream. Uploaded logs are published as immutable process outputs with reconciled_from provenance. The response contains the canonical result and may differ from input. Copy file tools require a matching operation_id, path, status=succeeded, digest and all six before/after snapshot and artifact reference fields. Directory deletion also requires matching before_tree_digest and integer deleted_entries. Snapshot status defaults to complete. Available snapshots must belong to this operation and workspace; all manifest bytes and frozen changed-file states are verified. Explicit snapshot_status=unavailable requires at least one side with all three references null; other sides remain verified. Reconciliation never recaptures, invents or restores missing snapshots. It preserves the gap and does not repeat the file effect. Verified snapshot dependencies receive retention pins. External-file receipts require exactly operation_id, path, root_path, status=succeeded, digest and both before_file_artifact_id/after_file_artifact_id fields, plus optional artifact_status. Identity and roots match the frozen target. Original bytes match expected_digest; writes match frozen UTF-8/Base64 content, and edits are recomputed when original bytes are available. Deletion has a null digest and after reference; creation has a null before reference. Artifact status defaults to complete. Explicit artifact_status=unavailable requires a null reference for an otherwise existing file side; supplied sides remain verified. Missing original edit bytes prevent full transformation verification; the resulting digest remains a human attestation. Known tool artifacts match operation, run and before/after file_stage. Uploaded evidence receives canonical tool artifact IDs with reconciled_from provenance. Reconciliation does not read or modify the current external file. |
| note | yes | `string` | minLength = 1 |

## `OutcomeRequirement`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | pattern = "^criterion:[a-f0-9]{64}$" |
| requirement | yes | `string` | minLength = 1 · maxLength = 2048 |
| kind | yes | `"behavior" \| "touch" \| "navigation" \| "editing" \| "transaction" \| "data_semantics" \| "backup_restore" \| "appearance" \| "documentation"` |  |
| viewport | no | `"any" \| "desktop" \| "narrow"` | default = "any" |
| persistent | no | `boolean` | default = false |

## `OutputRate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| invocation_id | no | `(string \| null)` | default = null |
| mode | yes | `"realtime" \| "average"` |  |
| tokens_per_second | no | `(number \| null)` | default = null |
| estimated | yes | `boolean` |  |
| incomplete | no | `boolean` | default = false |
| output_tokens | no | `integer` or `null` | default = null |
| model_duration_ms | no | `number` | default = 0 · minimum = 0 |
| model_calls | no | `integer` | default = 0 · minimum = 0 |
| window_ms | no | `integer` | default = 3000 |
| refresh_ms | no | `integer` | default = 1000 |
| sampled_at | yes | `string` | format = "date-time" |
| model_activity | no | [ModelActivity](#modelactivity) or `null` | Live model activity. Scheduled retries are separately retained in message history.<br>default = null |

</details>

<a id="group-p"></a>

<details>
<summary>P · 28</summary>

## `Permission`

Type `"workspace_readonly" \| "workspace_full" \| "full"`

## `PhaseEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"phase.change"` |  |
| payload | yes | [PhaseEventPayload](#phaseeventpayload) |  |

## `PhaseEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| intent | no | [IntentDecision](#intentdecision) or `null` |  |
| details | no | `{ [key: string]: unknown }` |  |
| phase | yes | `"context" \| "intent" \| "execute" \| "verify" \| "fix" \| "response"` |  |
| iteration | yes | `integer` | minimum = 0 |
| status | yes | `"started" \| "completed" \| "skipped" \| "failed"` |  |
| reason | no | `(string \| null)` |  |
| generation | no | `integer` or `null` | default = null · minimum = 1 |

## `PhaseSummary`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| intent | no | [IntentDecision](#intentdecision) or `null` | default = null |
| details | no | `{ [key: string]: unknown }` | default = {} |
| phase | yes | `"context" \| "intent" \| "execute" \| "verify" \| "fix" \| "response"` |  |
| iteration | yes | `integer` | minimum = 0 |
| status | yes | `"started" \| "completed" \| "skipped" \| "failed"` |  |
| reason | no | `(string \| null)` |  |
| usage | yes | [Usage](#usage) |  |
| generation | no | `integer` or `null` | default = null · minimum = 1 |

## `PipelineSettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| enabled | no | `boolean` | default = true |
| intent | no | `"auto" \| "always" \| "off"` | default = "auto" |
| intent_model_ref | no | `(string \| null)` | default = null |
| verification | no | [VerificationSettings](#verificationsettings) |  |

## `Plugin`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| name | yes | `string` |  |
| package_version | yes | `string` |  |
| package_digest | yes | [Digest](#digest) |  |
| source | yes | [ResourceSource](#resourcesource) |  |
| enabled | yes | `boolean` |  |
| environment_id | no | [Id](#id) or `null` |  |
| components | yes | [ResourceSource](#resourcesource) array |  |
| status | yes | `"installed" \| "disabled" \| "unavailable"` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `PluginPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Plugin](#plugin) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `PluginPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| enabled | yes | `boolean` |  |

## `Process`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| joint_browser | no | [HyperBrowserObservation](#hyperbrowserobservation) or `null` |  |
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| run_id | yes | [Id](#id) or `null` |  |
| job_id | yes | [Id](#id) or `null` |  |
| invocation_id | no | [Id](#id) or `null` |  |
| operation_id | yes | [Id](#id) |  |
| generation | yes | `integer` or `null` |  |
| execution_context | yes | [ExecutionContext](#executioncontext) |  |
| command_digest | yes | [Digest](#digest) |  |
| status | yes | `"starting" \| "running" \| "stopping" \| "exited" \| "failed" \| "recovery_required"` |  |
| started_at | no | `(string \| null)` |  |
| finished_at | no | `(string \| null)` |  |
| exit_code | yes | `integer` or `null` |  |
| termination_reason | yes | `("completed" \| "cancelled" \| "timeout" \| "budget" \| "error" \| "unknown" \| null)` |  |
| stdout_artifact_id | yes | [Id](#id) or `null` |  |
| stderr_artifact_id | yes | [Id](#id) or `null` |  |
| output_cursor | yes | [Cursor](#cursor) or `null` |  |

## `ProcessOutputEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"process.output"` |  |
| payload | yes | [ProcessOutputEventPayload](#processoutputeventpayload) |  |

## `ProcessOutputEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| process_id | yes | [Id](#id) |  |
| stream | yes | `"stdout" \| "stderr"` |  |
| output_offset | yes | `integer` | minimum = 0 |
| text | yes | `string` |  |
| artifact_id | yes | [Id](#id) |  |

## `ProcessPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Process](#process) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `ProcessStatusEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"process.status"` |  |
| payload | yes | [ProcessStatusEventPayload](#processstatuseventpayload) |  |

## `ProcessStatusEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| process_id | yes | [Id](#id) |  |
| version | yes | `integer` | minimum = 1 |
| status | yes | `"starting" \| "running" \| "stopping" \| "exited" \| "failed" \| "recovery_required"` |  |
| exit_code | yes | `integer` or `null` |  |
| termination_reason | no | `(string \| null)` |  |

## `ProcessStop`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_version | yes | `integer` | minimum = 1 |
| expected_generation | yes | `integer` or `null` |  |
| reason | no | `string` |  |

## `Provider`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| definition | yes | [ProviderDefinition](#providerdefinition) |  |
| source | yes | [ResourceSource](#resourcesource) |  |
| enabled | yes | `boolean` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `ProviderCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| definition | yes | [ProviderDefinition](#providerdefinition) |  |
| write_scope | yes | [WriteScope](#writescope) |  |
| enabled | no | `boolean` | default = false |

## `ProviderDefinition`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | yes | `string` | minLength = 1 |
| protocol | yes | `"openai_chat" \| "openai_responses" \| "anthropic_messages" \| "google_genai" \| "ollama_chat" \| "cohere_chat" \| "contextual_generate" \| "runpod_jobs" \| "kinetica_sql" \| "google_vertex" \| "anthropic_vertex" \| "bedrock_converse" \| "watsonx_chat" \| "oci_chat" \| "oci_deployment" \| "apple_foundation" \| "kalibr_router" \| "spendguard"` |  |
| integration_id | no | `(string \| null)` | Optional builtin selection; omission keeps the custom protocol configuration.<br>default = null |
| sdk_runtime_ref | no | `(string \| null)` | Optional historical SDK reference. Native adapters do not install or execute an SDK.<br>default = null |
| base_url | yes | `string` | format = "uri" |
| azure_openai | no | [AzureOpenAIOptions](#azureopenaioptions) or `null` | Required only for AzureChatOpenAI. Model profile names identify deployments.<br>default = null |
| shroud | no | [ShroudOptions](#shroudoptions) or `null` | Required only for 1Claw; credential_ref identifies its agent API key.<br>default = null |
| cloudflare | no | [CloudflareOptions](#cloudflareoptions) or `null` | Required only for Cloudflare Workers AI; identifies the account route.<br>default = null |
| credential_ref | no | `(string \| null)` | default = null |
| watsonx | no | [WatsonxOptions](#watsonxoptions) or `null` | default = null |
| oci | no | [OCIOptions](#ocioptions) or `null` | default = null |
| cloud_identity | no | [CloudIdentityOptions](#cloudidentityoptions) or `null` | default = null |
| kalibr | no | [KalibrOptions](#kalibroptions) or `null` | default = null |
| spendguard | no | [SpendGuardOptions](#spendguardoptions) or `null` | default = null |
| bedrock | no | [BedrockOptions](#bedrockoptions) or `null` | Required only for ChatBedrock; selects the explicit AWS region.<br>default = null |
| vertex | no | [VertexOptions](#vertexoptions) or `null` | Required only for Vertex; freezes project, region, and API version.<br>default = null |
| abso | no | [AbsoOptions](#absooptions) or `null` | Required only for ChatAbso; selects both upstream routing candidates.<br>default = null |
| model_profiles | yes | [ModelProfile](#modelprofile) array |  |
| embedding_profile | no | [EmbeddingProfile](#embeddingprofile) or `null` | default = null |
| fallback_model_refs | no | `Array<string>` |  |

## `ProviderIntegration`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | pattern = "^[a-z0-9][a-z0-9-]{0,79}$" |
| name | yes | `string` |  |
| built_in | no | `true` | default = true |
| kind | yes | `"native_sdk" \| "protocol" \| "alias"` |  |
| package | yes | `string` | Native integration package identity, not an installation instruction or proof of dependency compatibility. |
| import_path | yes | `string` |  |
| documentation_url | yes | `string` | format = "uri" |
| implementation_status | yes | `"available" \| "pending"` | Adapter implementation status, not installed credentials, service readiness, or online verification. |
| supported_protocols | yes | `Array<"openai_chat" \| "openai_responses" \| "anthropic_messages" \| "google_genai" \| "ollama_chat" \| "cohere_chat" \| "contextual_generate" \| "runpod_jobs" \| "kinetica_sql" \| "google_vertex" \| "anthropic_vertex" \| "bedrock_converse" \| "watsonx_chat" \| "oci_chat" \| "oci_deployment" \| "apple_foundation" \| "kalibr_router" \| "spendguard">` | Currently executable managed protocols. Empty for pending adapters; no silent protocol substitution. |
| default_base_urls | no | `{ [key: string]: string }` | Suggested public roots, never automatically contacted or substituted for explicit configuration. |
| alias_of | no | `(string \| null)` | default = null |
| constraints | no | `Array<string>` |  |

## `ProviderIntegrationCatalog`

Complete bounded builtin type catalog; no pagination, SDK import, model discovery, or network request.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| revision | yes | `string` |  |
| source_url | yes | `string` | format = "uri" |
| items | yes | [ProviderIntegration](#providerintegration) array |  |

## `ProviderPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Provider](#provider) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `ProviderPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| definition | no | [ProviderDefinition](#providerdefinition) |  |
| enabled | no | `boolean` |  |

## `ProviderScopeMigration`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| write_scope | yes | [WriteScope](#writescope) |  |
| preview_digest | yes | `string` | minLength = 1 |
| copy_credentials | no | `boolean` | default = false |

## `ProviderScopeMigrationResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| provider | yes | [Provider](#provider) |  |
| previous_provider_id | yes | `string` |  |
| updated_session_ids | no | `Array<string>` |  |
| copied_credential_ids | no | `Array<string>` |  |

## `ProviderScopePreview`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| provider_id | yes | `string` |  |
| source_scope | yes | [WriteScope](#writescope) |  |
| target_scope | yes | [WriteScope](#writescope) |  |
| digest | yes | `string` |  |
| credential_copies | no | `Array<string>` |  |
| session_ids | no | `Array<string>` |  |
| configuration_paths | no | `Array<string>` |  |
| blockers | no | `Array<string>` |  |

## `ProviderScopeTarget`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| write_scope | yes | [WriteScope](#writescope) |  |

## `ProviderTest`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| model_ref | no | `string` |  |
| test_kind | no | `"chat" \| "embedding"` | default = "chat" |

## `ProviderTestJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"provider_test"` |  |
| provider_id | yes | [Id](#id) |  |
| test_kind | yes | `"chat" \| "embedding"` |  |
| valid | yes | `boolean` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |
| usage | yes | [Usage](#usage) |  |

</details>

<a id="group-r"></a>

<details>
<summary>R · 26</summary>

## `RecordedFileChange`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| path | yes | `string` |  |
| kind | yes | `"add" \| "modify" \| "delete"` |  |
| before_hash | no | `(string \| null)` |  |
| after_hash | no | `(string \| null)` |  |
| before_artifact_id | no | `(string \| null)` |  |
| after_artifact_id | no | `(string \| null)` |  |
| continuous | no | `boolean` | default = true |
| added_lines | no | `integer` or `null` |  |
| deleted_lines | no | `integer` or `null` |  |
| line_stats_unavailable | no | `(string \| null)` |  |

## `RecoveryEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"recovery.required"` |  |
| payload | yes | [RecoveryEventPayload](#recoveryeventpayload) |  |

## `RecoveryEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| operation_ids | yes | [Id](#id) array |  |
| reason | yes | `string` |  |
| available_actions | yes | `Array<"reconcile" \| "resume" \| "abort">` |  |

## `Reducer`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"replace" \| "merge_disjoint" \| "unique_by_id"` |  |
| id_field | no | `string` | default = "id" |

## `ResourceSource`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| scope | yes | `"builtin" \| "user_common" \| "user_zeek" \| "workspace_common" \| "workspace_zeek" \| "plugin"` |  |
| scope_id | no | [Id](#id) or `null` |  |
| path | no | `(string \| null)` |  |
| qualified_name | yes | `string` |  |
| writable | yes | `boolean` |  |
| digest | no | [Digest](#digest) or `null` |  |

## `ResumePreview`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | minLength = 1 |
| version | no | `integer` | default = 1 · minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| preview_id | yes | `string` |  |
| side_effects | yes | [Operation](#operation) array |  |
| file_differences | yes | [ChangeFile](#changefile) array |  |
| source_run_id | yes | `string` |  |
| source_version | yes | `integer` | minimum = 1 |
| session_id | yes | `string` |  |
| checkpoint_ref | yes | [CheckpointRef](#checkpointref) |  |
| checkpoint_generation | yes | `integer` | minimum = 1 |
| impact_digest | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| expires_at | yes | `string` | format = "date-time" |
| filesystem_action | no | `"keep_current_copy"` | default = "keep_current_copy" |
| working_copy_id | no | `(string \| null)` | default = null |
| current_snapshot_id | no | `(string \| null)` | default = null |
| comparison_snapshot_id | no | `(string \| null)` | default = null |
| comparison_kind | yes | `"run_baseline" \| "copy_baseline" \| "no_workspace"` |  |
| changed_paths | no | `Array<string>` |  |
| prior_operation_ids | no | `Array<string>` |  |
| warnings | no | `Array<string>` |  |

## `ResumePreviewCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| checkpoint_ref | yes | [CheckpointRef](#checkpointref) |  |
| expected_generation | yes | `integer` | minimum = 1 |

## `Run`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default = null |
| harness_mode_source | no | `("draft" \| "workspace" \| "user" \| "default" \| null)` | default = null |
| pending_hyper_adoption | no | `(string \| null)` | Selected work item awaiting a native execution boundary. Selection grants no execution authority. |
| execution_limit_ref | no | `(string \| null)` |  |
| execution_limit | no | [RunExecutionLimit](#runexecutionlimit) or `null` |  |
| awaiting_children | no | `boolean` | The coordinator waits for background child progress; this run remains active.<br>default = false |
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| turn_id | yes | [Id](#id) |  |
| session_id | yes | [Id](#id) |  |
| status | yes | [RunStatus](#runstatus) |  |
| reason | no | `string` | Safe public reason for the latest run status; retained across snapshot reloads. |
| generation | yes | `integer` | minimum = 1 |
| thread_id | yes | [Id](#id) |  |
| workflow_version_id | no | [Id](#id) or `null` |  |
| config_digest | yes | [Digest](#digest) |  |
| graph_version | yes | `string` |  |
| elapsed_ms | yes | `integer` | minimum = 0 |
| prior_elapsed_ms | no | `integer` | Active runtime accumulated by earlier safe-handoff segments; add elapsed_ms for display only.<br>default = 0 · minimum = 0 |
| checkpoint_ref | no | [CheckpointRef](#checkpointref) or `null` |  |
| checkpoint_sync | yes | `"unverified" \| "confirmed" \| "mismatch"` |  |
| pending_input_ids | yes | [Id](#id) array |  |
| pending_approval_ids | yes | [Id](#id) array |  |
| usage | yes | [Usage](#usage) |  |
| origin_run_id | no | [Id](#id) or `null` |  |
| retry_of_run_id | no | [Id](#id) or `null` |  |
| phases | yes | [PhaseSummary](#phasesummary) array |  |
| development_id | no | `(string \| null)` | default = null |

## `RunAccepted`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness_selection_applied | no | `boolean` | default = false |
| turn_id | yes | [Id](#id) |  |
| run_id | yes | [Id](#id) |  |
| status | yes | [RunStatus](#runstatus) |  |
| generation | yes | `integer` | minimum = 1 |
| version | yes | `integer` | minimum = 1 |
| links | yes | `{ [key: string]: string }` |  |

## `RunCancel`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_version | yes | `integer` | minimum = 1 |
| expected_generation | yes | `integer` | minimum = 1 |
| reason | no | `string` |  |

## `RunChanges`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| session_id | yes | `string` |  |
| status | yes | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |
| revision | yes | `string` | pattern = "^sha256:[a-f0-9]{64}$" |
| files | yes | [RecordedFileChange](#recordedfilechange) array |  |
| total | yes | `integer` | minimum = 0 |
| next_offset | no | `integer` or `null` |  |
| unknown_operations | no | `integer` | default = 0 · minimum = 0 |
| active_operations | no | `integer` | default = 0 · minimum = 0 |

## `RunEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"run.created" \| "run.status" \| "run.finished"` |  |
| payload | yes | [RunEventPayload](#runeventpayload) |  |

## `RunEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| awaiting_children | no | `boolean` | Distinguishes a background-child wait from unchanged running heartbeats. |
| status | yes | [RunStatus](#runstatus) |  |
| reason | no | `(string \| null)` |  |
| version | yes | `integer` | minimum = 1 |

## `RunExecutionLimit`

Host-issued permission ceiling bound to a Run and its source mandate.

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| development_history_only | no | `boolean` | Restrict automatic conversation history to this independent development.<br>default = false |
| source_passages_verified | no | `boolean` | default = false |
| allowed_model_routes | no | `({ [key: string]: string } \| null)` |  |
| id | yes | [Id](#id) |  |
| work_item_id | yes | [Id](#id) |  |
| mandate_id | yes | [Id](#id) |  |
| mandate_revision | yes | `integer` | minimum = 1 |
| permission_level | yes | `"workspace_readonly" \| "workspace_full" \| "full"` |  |
| authorized_permission | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| permission_epoch | no | `integer` | default = 0 · minimum = 0 |

## `RunInput`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| run_id | yes | [Id](#id) |  |
| kind | yes | `"steer" \| "answer"` |  |
| status | yes | `"pending" \| "applied" \| "rejected" \| "superseded"` |  |
| expected_generation | yes | `integer` | minimum = 1 |
| applied_generation | yes | `integer` or `null` |  |
| input | yes | [UserInput](#userinput) |  |
| question_id | no | [Id](#id) or `null` |  |

## `RunInputCreate`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"steer" \| "answer"` |  |
| input | yes | [UserInput](#userinput) |  |
| expected_generation | yes | `integer` | minimum = 1 |
| question_id | no | [Id](#id) |  |

## `RunInputPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [RunInput](#runinput) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `RunMetrics`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| harness_mode | yes | `("standard" \| "sim" \| null)` |  |
| harness_mode_source | yes | `("draft" \| "workspace" \| "user" \| "default" \| null)` |  |
| requests | yes | `integer` | minimum = 0 |
| usage | yes | [Usage](#usage) |  |
| partial_usage | no | Map to [UsageSubtotal](#usagesubtotal) |  |
| actor | yes | Map to [UsageBreakdown](#usagebreakdown) |  |
| activity | yes | Map to [UsageBreakdown](#usagebreakdown) |  |
| input_estimates | yes | `{ [key: string]: (number \| null) }` |  |
| latest_input | yes | `{ [key: string]: (number \| null) }` |  |
| working_context | yes | `{ [key: string]: (number \| string) }` |  |

## `RunPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Run](#run) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `RunQuestion`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| run_id | yes | [Id](#id) |  |
| generation | yes | `integer` | minimum = 1 |
| status | yes | `"pending" \| "answer_received" \| "answered" \| "superseded" \| "cancelled"` |  |
| prompt | yes | `string` |  |
| input_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| reason | yes | `string` |  |
| input_id | no | [Id](#id) or `null` |  |

## `RunQuestionPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [RunQuestion](#runquestion) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `RunRecoveryChangedEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"run.recovery.changed"` |  |
| payload | yes | [RunRecoveryChangedEventPayload](#runrecoverychangedeventpayload) |  |

## `RunRecoveryChangedEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| operation_id | yes | [Id](#id) |  |
| operation_version | yes | `integer` | minimum = 1 |
| operation_generation | yes | `integer` | Generation that issued the original operation.<br>minimum = 1 |
| status | yes | `"unknown" \| "succeeded" \| "not_started" \| "failed"` |  |
| source | yes | `"user" \| "executor"` |  |

## `RunResume`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_version | yes | `integer` | minimum = 1 |
| expected_generation | yes | `integer` | minimum = 1 |
| action | yes | `"continue" \| "replay"` |  |
| checkpoint_ref | yes | [CheckpointRef](#checkpointref) |  |
| resume_values | no | [JsonObject](#jsonobject) |  |
| preview_id | no | [Id](#id) |  |
| impact_digest | no | [Digest](#digest) |  |

## `RunSnapshot`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| snapshot_version | yes | `integer` | minimum = 1 |
| snapshot_cursor | yes | [Cursor](#cursor) |  |
| run | yes | [Run](#run) |  |
| messages | yes | [Message](#message) array |  |
| approvals | yes | [Approval](#approval) array |  |
| invocations | yes | [Invocation](#invocation) array |  |
| checkpoint_sync | yes | `"unverified" \| "confirmed" \| "mismatch"` |  |
| page_links | yes | `{ [key: string]: string }` |  |
| questions | yes | [RunQuestion](#runquestion) array |  |
| inputs | yes | [RunInput](#runinput) array |  |

## `RunStatus`

Type `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"`

</details>

<a id="group-s"></a>

<details>
<summary>S · 39</summary>

## `Scope`

Type `"user" \| "workspace" \| "session"`

## `SearchSettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| provider | no | `"tavily" \| "brave"` | default = "tavily" |
| credential_ref | no | [Id](#id) or `null` |  |
| enabled | no | `boolean` | default = true |

## `ServerEvent`

One JSON data object inside an SSE frame. The transport remains text/event-stream, not a JSON array.

Type [HyperContextEvent](#hypercontextevent) or [HyperDispatchEvent](#hyperdispatchevent) or [HyperObjectiveEvent](#hyperobjectiveevent) or [HyperInputEvent](#hyperinputevent) or [HyperConversationEvent](#hyperconversationevent) or [HyperTaskEvent](#hypertaskevent) or [HyperNotificationEvent](#hypernotificationevent) or [RunEvent](#runevent) or [AttemptEvent](#attemptevent) or [MessageDeltaEvent](#messagedeltaevent) or [MessageCompletedEvent](#messagecompletedevent) or [MessageFailedEvent](#messagefailedevent) or [ToolCallDeltaEvent](#toolcalldeltaevent) or [ToolExecutionEvent](#toolexecutionevent) or [SubagentEvent](#subagentevent) or [PhaseEvent](#phaseevent) or [ApprovalEvent](#approvalevent) or [InputRequestEvent](#inputrequestevent) or [InputProgressEvent](#inputprogressevent) or [CheckpointEvent](#checkpointevent) or [RecoveryEvent](#recoveryevent) or [RunRecoveryChangedEvent](#runrecoverychangedevent) or [UsageEvent](#usageevent) or [ContextEvent](#contextevent) or [MemoryEvent](#memoryevent) or [ChangeSetEvent](#changesetevent) or [ArtifactEvent](#artifactevent) or [JobEvent](#jobevent) or [ProcessStatusEvent](#processstatusevent) or [ProcessOutputEvent](#processoutputevent) or [McpStatusEvent](#mcpstatusevent) or [ConfigurationEvent](#configurationevent) or [WorkflowNodeEvent](#workflownodeevent) or [FileChangeEvent](#filechangeevent)

## `ServiceSettings`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness_mode | no | `"standard" \| "sim"` | default = "standard" |
| available_harness_modes | no | `Array<"standard" \| "sim">` |  |
| pipeline | no | [PipelineSettings](#pipelinesettings) |  |
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| limits | yes | [Limits](#limits) |  |
| search | yes | [SearchSettings](#searchsettings) |  |
| memory | yes | [MemorySettings](#memorysettings) |  |
| default_model_ref | no | `(string \| null)` | Service default used after turn, session, agent, and workspace model preferences.<br>default = null |
| allowed_origins | yes | `Array<string>` |  |
| diagnostics | no | [Diagnostic](#diagnostic) array |  |
| exports | no | [ExportSettings](#exportsettings) |  |
| working_copies | no | [WorkingCopySettings](#workingcopysettings) |  |
| forks | no | [ForkSettings](#forksettings) | Service-level fork limits. Only user configuration may set these limits. |
| context | no | [ContextSettings](#contextsettings) |  |
| installations | no | [InstallationSettings](#installationsettings) |  |

## `Session`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| reasoning_effort | no | `string` or `null` | Session override for the selected main model; null inherits its configured default. Applies to newly accepted runs.<br>default = null · pattern = "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "workspace_full" |
| id | yes | `string` | minLength = 1 |
| version | no | `integer` | default = 1 · minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| deleted_at | no | `(string \| null)` | default = null |
| purged_at | no | `(string \| null)` | default = null |
| deletion_job_id | no | `(string \| null)` | default = null |
| workspace_id | yes | `(string \| null)` |  |
| title | yes | `string` |  |
| model_ref | no | `(string \| null)` | default = null |
| execution_mode | yes | `"trusted_local" \| "isolated"` |  |
| parent_session_id | no | `(string \| null)` | default = null |
| working_copy_id | no | `(string \| null)` | default = null |
| active_run_id | no | `(string \| null)` | default = null |
| archived | no | `boolean` | default = false |
| context_epoch | no | `integer` | default = 0 · minimum = 0 |

## `SessionActivity`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| session_id | yes | `string` |  |
| can_delete | yes | `boolean` |  |
| resources | yes | [SessionActivityItem](#sessionactivityitem) array |  |

## `SessionActivityItem`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `string` |  |
| id | yes | `string` |  |
| status | yes | `string` |  |

## `SessionContextWindow`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| session_id | yes | `string` |  |
| run_id | no | `(string \| null)` | default = null |
| context_epoch | yes | `integer` | minimum = 0 |
| context_version | yes | `integer` | minimum = 0 |
| status | yes | `"ready" \| "unavailable"` |  |
| model_ref | no | `(string \| null)` | default = null |
| estimated_input_tokens | no | `integer` or `null` | default = null |
| conversation_tokens | no | `integer` or `null` | default = null |
| system_tokens | no | `integer` or `null` | default = null |
| tool_tokens | no | `integer` or `null` | default = null |
| context_window_tokens | no | `integer` or `null` | default = null |
| output_reserve_tokens | no | `integer` or `null` | default = null |
| input_capacity_tokens | no | `integer` or `null` | default = null |
| compression_threshold_tokens | no | `integer` or `null` | default = null |
| error_margin_tokens | no | `integer` or `null` | default = null |
| expected_growth_tokens | no | `integer` or `null` | default = null |
| compaction_recommended | no | `boolean` | default = false |
| context_window_kind | no | `"shared" \| "input"` | default = "shared" |
| remaining_tokens | no | `integer` or `null` | default = null |
| automatic_compression | yes | `boolean` |  |
| overhead_observed | no | `boolean` | default = false |
| diagnostics | no | [Diagnostic](#diagnostic) array |  |

## `SessionDeleteJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | no | `"session_delete"` | default = "session_delete" |
| session_id | yes | `string` | minLength = 1 |
| deleted_messages | no | `integer` | default = 0 · minimum = 0 |
| retained_shared_messages | no | `integer` | default = 0 · minimum = 0 |
| deleted_artifacts | no | `integer` | default = 0 · minimum = 0 |
| deleted_snapshots | no | `integer` | default = 0 · minimum = 0 |
| deleted_blobs | no | `integer` | default = 0 · minimum = 0 |
| deleted_working_copies | no | `integer` | default = 0 · minimum = 0 |

## `SessionFromMessage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default = null |
| verification_strategy | no | `("standard" \| "goal" \| null)` | Atomically select the first task's verification strategy without changing permissions.<br>default = null |
| reasoning_effort | no | `string` or `null` | Session override for the selected main model; null inherits its configured default.<br>default = null · pattern = "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "workspace_full" |
| workspace_id | yes | `(string \| null)` |  |
| execution_mode | yes | `"trusted_local" \| "isolated"` |  |
| input | yes | [UserInput](#userinput) |  |
| model_ref | no | `(string \| null)` | default = null |

## `SessionPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Session](#session) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `SessionPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_id | no | `string` | Attach a workspace to an idle projectless session. Existing workspace bindings and frozen run configurations cannot be changed; null is not allowed.<br>minLength = 1 |
| reasoning_effort | no | `string` or `null` | Omit to preserve the session preference; null restores the selected model default. Applies to newly accepted runs.<br>pattern = "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | Applies immediately to subsequent tool dispatches in this session, including active delegates. Does not change other sessions. |
| title | no | `string` |  |
| model_ref | no | `(string \| null)` |  |
| archived | no | `boolean` |  |

## `SessionStarted`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| session | yes | [Session](#session) |  |
| run | yes | [RunAccepted](#runaccepted) |  |
| title_job_id | no | `(string \| null)` | default = null |

## `SessionStop`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| expected_version | yes | `integer` | minimum = 1 |

## `SessionTitleJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | no | `"session_title"` | default = "session_title" |
| session_id | yes | `string` | minLength = 1 |
| title | yes | `string` |  |
| applied | no | `boolean` | default = false |
| usage | no | [Usage](#usage) |  |

## `SessionTree`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| root_session_id | yes | `string` | minLength = 1 |
| sessions | yes | [Session](#session) array |  |
| snapshot_cursor | yes | `string` | minLength = 1 |

## `SettingsPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness_mode | no | `"standard" \| "sim"` |  |
| pipeline | no | [PipelineSettings](#pipelinesettings) |  |
| limits | no | [Limits](#limits) |  |
| search | no | [SearchSettings](#searchsettings) |  |
| memory | no | [MemorySettings](#memorysettings) |  |
| default_model_ref | no | `(string \| null)` | Omit to keep the current default; null clears it for subsequent turns. |
| allowed_origins | no | `Array<string>` |  |
| exports | no | [ExportSettings](#exportsettings) |  |
| working_copies | no | [WorkingCopySettings](#workingcopysettings) |  |
| forks | no | [ForkSettings](#forksettings) | Service-level fork limits. Only user configuration may set these limits. |
| context | no | [ContextSettings](#contextsettings) |  |
| installations | no | [InstallationSettings](#installationsettings) |  |

## `ShareCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| preview_id | yes | [Id](#id) |  |
| content_digest | yes | [Digest](#digest) |  |
| visibility | no | `"public" \| "secret"` | default = "public" |
| credential_ref | yes | [Id](#id) |  |

## `ShareJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"share"` |  |
| gist_id | yes | `string` |  |
| gist_url | yes | `string` | format = "uri" |
| visibility | yes | `"public" \| "secret"` |  |

## `SharePreview`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| preview_id | yes | [Id](#id) |  |
| visibility | yes | `"public" \| "secret"` | default = "public" |
| content_digest | yes | [Digest](#digest) |  |
| files | yes | `Array<{ "name": string; "content": string; [key: string]: unknown }>` |  |
| excluded_artifact_ids | yes | [Id](#id) array |  |
| expires_at | yes | `string` | format = "date-time" |
| description | no | `string` | default = "" |

## `SharePreviewCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| visibility | no | `"public" \| "secret"` | default = "public" |
| description | no | `string` |  |
| options | yes | [ExportOptions](#exportoptions) |  |

## `ShroudOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| agent_id | yes | `string` | pattern = "^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$" |
| upstream_provider | yes | `string` | pattern = "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$" |

## `Skill`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| definition | yes | [SkillDefinition](#skilldefinition) |  |
| source | yes | [ResourceSource](#resourcesource) |  |
| enabled | yes | `boolean` |  |
| resource_paths | yes | `Array<string>` |  |
| overridden_sources | no | [ResourceSource](#resourcesource) array |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `SkillCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| definition | yes | [SkillDefinition](#skilldefinition) |  |
| write_scope | yes | [WriteScope](#writescope) |  |
| enabled | no | `boolean` | default = true |

## `SkillDefinition`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | yes | `string` | minLength = 1 · maxLength = 64 · pattern = "^[a-z0-9]+(?:-[a-z0-9]+)*$" |
| description | yes | `string` | minLength = 1 · maxLength = 1024 |
| body | yes | `string` |  |
| license | no | `string` |  |
| compatibility | no | `string` | minLength = 1 · maxLength = 500 |
| metadata | no | `{ [key: string]: string }` |  |
| allowed_tools | no | `Array<string>` |  |
| when_to_use | no | `string` |  |

## `SkillPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Skill](#skill) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `SkillPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| definition | no | [SkillDefinition](#skilldefinition) |  |
| enabled | no | `boolean` |  |

## `SkillValidation`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| definition | yes | [SkillDefinition](#skilldefinition) |  |
| directory_name | no | `string` |  |

## `SourceReference`

Type `({ "kind": "local"; "path": string } \| { "kind": "git"; "url": string; "ref"?: (string \| null) } \| { "kind": "artifact"; "artifact_id": Schemas["Id"] })`

## `SpendGuardOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| model_ref | yes | `string` | minLength = 1 |
| tenant_id | yes | `string` | minLength = 1 |
| socket_path | yes | `string` | minLength = 1 |
| budget_id | yes | `string` | minLength = 1 |
| window_instance_id | yes | `string` | minLength = 1 |
| unit | yes | Map to [JsonValue](#jsonvalue) |  |
| pricing | yes | Map to [JsonValue](#jsonvalue) |  |
| claim_amount_atomic | yes | `string` | pattern = "^[1-9][0-9]{0,29}$" |

## `StartupRecoveryProgress`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| phase | yes | `"checking" \| "completed"` |  |
| total | yes | `integer` | minimum = 0 |
| remaining | yes | `integer` | minimum = 0 |
| needs_review | yes | `integer` | minimum = 0 |

## `StdioConnectionConfig`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| transport | yes | `"stdio"` |  |
| command | yes | `string` | minLength = 1 |
| args | no | `Array<string>` |  |
| env | no | `{ [key: string]: string }` |  |
| cwd | no | `string` |  |
| execution_mode | yes | [ExecutionMode](#executionmode) |  |
| trusted_host | no | `boolean` | default = false |
| workspace_access | no | `"workspace_readonly" \| "workspace_full"` | Isolated stdio mount ceiling; writable mounts require writable session and agent permissions. Trusted host processes are not OS-sandboxed by this field.<br>default = "workspace_readonly" |
| network_targets | no | [NetworkTarget](#networktarget) array | Reviewed egress destinations for isolated stdio. Empty means no outbound proxy.<br>default = [] · maxItems = 64 |

## `SubagentEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"subagent.event"` |  |
| payload | yes | [SubagentEventPayload](#subagenteventpayload) |  |

## `SubagentEventPayload`

Type `({ "kind": "invocation"; "invocation_id": Schemas["Id"]; "parent_invocation_id": (Schemas["Id"] \| null); "agent_name": (string \| null); "status": Schemas["RunStatus"]; "summary": (string \| null); "context_url": string } \| { "kind": "task"; "action": "cancel_requested"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "status": "queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"; "revision": number } \| ({ "kind": "message"; "action": "message_queued" \| "message_delivered"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "message_id": (Schemas["Id"] \| null); "message_cursor": number }))`

## `SubagentInvocationEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"invocation"` |  |
| invocation_id | yes | [Id](#id) |  |
| parent_invocation_id | yes | [Id](#id) or `null` |  |
| agent_name | yes | `(string \| null)` |  |
| status | yes | [RunStatus](#runstatus) |  |
| summary | yes | `(string \| null)` |  |
| context_url | yes | `string` | format = "uri-reference" |

## `SubagentMessageEventPayload`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"message"` |  |
| action | yes | `"message_queued" \| "message_delivered"` |  |
| task_id | yes | [Id](#id) |  |
| development_id | yes | [Id](#id) |  |
| message_id | yes | [Id](#id) or `null` | The individually queued message ID; null for cumulative delivery confirmation. |
| message_cursor | yes | `integer` | Queued message sequence or the durable checkpoint's cumulative delivery cursor.<br>minimum = 1 |

## `SubagentTaskEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"task"` |  |
| action | yes | `"cancel_requested"` |  |
| task_id | yes | [Id](#id) |  |
| development_id | yes | [Id](#id) |  |
| status | yes | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` |  |
| revision | yes | `integer` | minimum = 1 |

## `SubgraphNode`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| type | yes | `"subgraph"` |  |
| input_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| bindings | yes | Map to [Binding](#binding) |  |
| permission | no | [Permission](#permission) |  |
| timeout_seconds | no | `integer` | minimum = 1 |
| on_error | no | [ErrorPolicy](#errorpolicy) |  |
| state_writes | no | [JsonObject](#jsonobject) |  |
| workflow_ref | yes | `string` | minLength = 1 |
| workflow_digest | yes | [Digest](#digest) |  |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |

## `SynthesisCitation`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source | yes | [HyperReportReference](#hyperreportreference) |  |
| quote | yes | `string` | minLength = 1 |
| claim_numbers | no | `Array<number>` |  |

</details>

<a id="group-t"></a>

<details>
<summary>T · 9</summary>

## `ToolCallDeltaEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"tool_call.delta"` |  |
| payload | yes | [ToolCallDeltaEventPayload](#toolcalldeltaeventpayload) |  |

## `ToolCallDeltaEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| message_id | no | [Id](#id) |  |
| block_id | no | [Id](#id) |  |
| tool_call_id | yes | [Id](#id) |  |
| operation_id | no | [Id](#id) or `null` |  |
| tool_name | yes | `string` |  |
| delta_index | yes | `integer` | minimum = 0 |
| arguments_delta | yes | `string` |  |
| arguments_reset | no | `boolean` | Replace the saved argument text when true; otherwise append arguments_delta.<br>default = false |
| source | no | `"stream" \| "final"` | Native incremental output or backfill from the completed model output. |

## `ToolExecutionEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"tool.execution"` |  |
| payload | yes | [ToolExecutionEventPayload](#toolexecutioneventpayload) |  |

## `ToolExecutionEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| tool_call_id | yes | [Id](#id) |  |
| operation_id | yes | [Id](#id) or `null` | Null for read-only tools or calls rejected before a side-effect operation is registered. |
| tool_name | yes | `string` |  |
| status | yes | `"not_started" \| "running" \| "succeeded" \| "failed" \| "unknown"` |  |
| input | no | [JsonObject](#jsonobject) |  |
| output | no | [JsonValue](#jsonvalue) |  |
| output_artifact_id | no | [Id](#id) or `null` |  |
| error | no | [Diagnostic](#diagnostic) or `null` |  |

## `ToolPermissionSettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| automatic_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "workspace_full" |
| max_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default = "full" |
| allowed_tools | no | `(Array<string> \| null)` | default = null · uniqueItems = true |

## `Turn`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| session_id | yes | [Id](#id) |  |
| ordinal | yes | `integer` | minimum = 1 |
| status | yes | `"queued" \| "active" \| "completed" \| "failed" \| "cancelled"` |  |
| input | yes | [UserInput](#userinput) |  |
| effective_run_id | yes | [Id](#id) or `null` |  |

## `TurnCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default = null |
| verification_policy_target | no | [VerificationPolicyTarget](#verificationpolicytarget) or `null` | default = null |
| verification_strategy | no | `("standard" \| "goal" \| null)` | Initial policy for a newly admitted task. Existing tasks use versioned Goal controls.<br>default = null |
| input | yes | [UserInput](#userinput) |  |
| model_ref | no | `(string \| null)` |  |
| busy_action | no | `"reject" \| "queue"` | default = "queue" |
| development_action | no | `"auto" \| "new" \| "continue"` | default = "auto" |
| development_id | no | `(string \| null)` | default = null |

## `TurnPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Turn](#turn) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `TurnRetry`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| retry_of_run_id | yes | [Id](#id) |  |
| model_ref | no | `(string \| null)` |  |

</details>

<a id="group-u"></a>

<details>
<summary>U · 9</summary>

## `UnknownOperationPage`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength = 1 |
| has_running_operations | no | `boolean` | A native operation or its owned process is still executing and prevents continuation.<br>default = false |
| items | yes | [UnknownOperationReference](#unknownoperationreference) array |  |
| next_cursor | no | `string` or `null` | default = null |

## `UnknownOperationReference`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | [Id](#id) |  |
| created_at | yes | `string` | format = "date-time" |
| version | yes | `integer` | minimum = 1 |
| generation | yes | `integer` | minimum = 1 |
| action_digest | yes | [Digest](#digest) |  |
| tool | no | `string` or `null` | default = null |

## `Usage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| cache_read_tokens | no | `integer` or `null` | Reported cache reads within input_tokens. Omitted when unavailable. |
| cache_creation_tokens | no | `integer` or `null` | Reported cache writes within input_tokens. Omitted when unavailable. |
| reasoning_tokens | no | `integer` or `null` | Reported reasoning within output_tokens. Omitted when unavailable. |
| input_tokens | no | `integer` or `null` |  |
| output_tokens | no | `integer` or `null` |  |
| total_tokens | no | `integer` or `null` |  |
| cost_amount | no | `(number \| null)` |  |
| currency | no | `(string \| null)` |  |
| estimated | yes | `boolean` |  |
| source | yes | `"provider" \| "local_estimate" \| "unavailable"` |  |

## `UsageBreakdown`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| requests | yes | `integer` | minimum = 0 |
| input_tokens | yes | `integer` or `null` |  |
| output_tokens | yes | `integer` or `null` |  |
| total_tokens | yes | `integer` or `null` |  |
| cache_read_tokens | yes | `integer` or `null` |  |
| cache_creation_tokens | yes | `integer` or `null` |  |
| reasoning_tokens | yes | `integer` or `null` |  |
| partial_usage | no | Map to [UsageSubtotal](#usagesubtotal) |  |

## `UsageEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"token.usage"` |  |
| payload | yes | [UsageEventPayload](#usageeventpayload) |  |

## `UsageEventPayload`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| model_ref | no | `(string \| null)` | Configured model used by this attempt; null for non-model attempts or unavailable model metadata. |
| usage_record_id | yes | [Id](#id) |  |
| usage | yes | [Usage](#usage) |  |
| cumulative | yes | `boolean` |  |

## `UsageSubtotal`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| known_sum | yes | `integer` | minimum = 0 |
| reported_requests | yes | `integer` | minimum = 1 |

## `UserInput`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| content_blocks | yes | [InputBlock](#inputblock) array | minItems = 1 |
| attachments | no | [Id](#id) array | default = [] · uniqueItems = true |
| mentioned_agents | no | `Array<string>` | Forced specialist references for turns and steering inputs. Answers cannot request new specialists.<br>default = [] · uniqueItems = true |
| selected_skill_ids | no | `Array<string>` | Explicit skill resource IDs to load before the main Agent processes this input.<br>uniqueItems = true |

## `UserOutcome`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| requirement | yes | `string` | One independently verifiable result promised to the user, derived from the request before inspecting implementation tests. Separate required screens and operations.<br>minLength = 1 · maxLength = 1024 |
| kind | yes | `"behavior" \| "touch" \| "navigation" \| "editing" \| "transaction" \| "data_semantics" \| "backup_restore" \| "appearance" \| "documentation"` | touch: a requested touchscreen action and its visible result, separate from keyboard and mouse controls; navigation: reach a required view from the actual entry; editing: update existing record fields and reopen them; transaction: commit a business action such as a sale or refund and check resulting balances or records, not transient input fields. Separate record editing from transactions; data_semantics: reject invalid values of the correct primitive type and accept valid boundaries; backup_restore: restore persisted records from the promised browser JSON backup after local corruption; appearance: rendered layout; documentation: inspected prose only; behavior: other executed functionality. |
| viewports | yes | `Array<"desktop" \| "narrow">` | Use desktop and narrow for UI outcomes requested on computers and phones. Each becomes a separate obligation. Leave empty for outcomes independent of layout.<br>maxItems = 2 |
| persistent | yes | `boolean` | Whether saved progress, edited fields or a committed result must survive reload. |

</details>

<a id="group-v"></a>

<details>
<summary>V · 7</summary>

## `ValidationResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| valid | yes | `boolean` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |
| compiled_graph_digest | no | [Digest](#digest) or `null` |  |
| capabilities | no | [JsonObject](#jsonobject) |  |

## `VerificationCheck`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| outcome_requirements | no | [OutcomeRequirement](#outcomerequirement) array | maxItems = 40 |
| coverage_requirements | no | [CoverageRequirement](#coveragerequirement) array | maxItems = 12 |
| name | yes | `string` | pattern = "^[a-zA-Z0-9_-]{1,64}$" |
| executor | no | `"command" \| "worker"` | default = "worker" |
| template_ref | no | `(string \| null)` | default = null |
| command | no | [CommandInput](#commandinput) or `null` | default = null |
| stage | yes | `"test" \| "review" \| "lint"` |  |
| instructions | yes | `string` | minLength = 1 · maxLength = 32768 |
| paths | no | `Array<string>` | maxItems = 256 |
| requires_process | no | `boolean` | default = false |
| required | no | `boolean` | default = true |
| enabled | no | `boolean` | default = true |

## `VerificationPolicy`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| format | no | `"zeek.verification-policy/1"` | default = "zeek.verification-policy/1" |
| strategy | no | `"standard" \| "goal"` | default = "standard" |
| revision | no | `integer` | default = 1 · minimum = 1 |
| source_id | no | `(string \| null)` | default = null |

## `VerificationPolicyTarget`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| development_id | yes | `string` | minLength = 1 |
| expected_revision | yes | `integer` | minimum = 0 |

## `VerificationReport`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| user_answer | no | `(string \| null)` | A brief natural answer for the user, in their conversational language. Explain this assignment's result and concrete remaining limitation in a few sentences; do not claim overall delivery. Keep machine identifiers, receipt inventories and detailed findings in the other report fields. This answer is presentation, never acceptance evidence.<br>default = null |
| status | yes | `"passed" \| "failed" \| "blocked" \| "skipped"` |  |
| summary | yes | `string` | Concise coordinator verdict and material coverage limits, separate from user_answer. Put requirement-specific evidence in acceptance_items and actionable defects in findings; do not repeat their full inventories, logs or source text here.<br>minLength = 1 · maxLength = 32768 |
| findings | yes | `Array<string>` | Actionable gaps in required outcomes, with concrete evidence and affected paths. Keep completed coverage in acceptance_items and non-blocking limitations in summary, not in this repair list. Do not invent a defect to populate findings.<br>maxItems = 64 |
| affected_paths | yes | `Array<string>` | maxItems = 256 |
| dependency_paths | yes | `Array<string>` | maxItems = 1024 |
| process_ids | yes | `Array<string>` | Managed process receipts supporting this verdict. For passed, cite only successful completed checks. Explain superseded harness failures in summary, not as passing evidence. Never omit an unresolved relevant failure to claim success.<br>maxItems = 256 |
| acceptance_items | no | [AcceptanceEvidence](#acceptanceevidence) array | Evidence for distinct required outcomes. Keep each item's actual dependencies and cited process IDs so unaffected evidence can be reused after a focused repair. Describe each requirement's evidence once, without duplicating the full summary. This refines one report and does not request additional agents or test layers.<br>maxItems = 64 |

## `VerificationSettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| enabled | no | `boolean` | default = true |
| automatic | no | `boolean` | default = true |
| max_repairs | no | `integer` | default = 3 · minimum = 0 · maximum = 3 |
| checks | no | [VerificationCheck](#verificationcheck) array | maxItems = 32 |

## `VertexOptions`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| project | yes | `string` | pattern = "^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$" |
| location | yes | `string` | pattern = "^[a-z0-9][a-z0-9-]{0,62}$" |
| api_version | no | `"v1" \| "v1beta1"` | default = "v1" |

</details>

<a id="group-w"></a>

<details>
<summary>W · 37</summary>

## `WatsonxOptions`

Additional properties `false` · Conditions oneOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| api_version | yes | `string` | pattern = "^\\d{4}-\\d{2}-\\d{2}$" |
| project_id | no | `(string \| null)` | default = null |
| space_id | no | `(string \| null)` | default = null |
| mode | no | `"foundation" \| "deployment"` | default = "foundation" |
| auth_mode | no | `"iam_api_key" \| "bearer"` | default = "iam_api_key" |
| iam_url | no | `string` | default = "https://iam.cloud.ibm.com/identity/token" |

## `Workflow`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| name | yes | `string` |  |
| description | yes | `string` |  |
| source | yes | [ResourceSource](#resourcesource) |  |
| enabled | yes | `boolean` |  |
| current_version_id | yes | [Id](#id) or `null` |  |
| node_types | yes | `Array<"agent" \| "branch" \| "approval" \| "mcp_tool" \| "subgraph">` |  |
| template_document | no | [WorkflowDocument](#workflowdocument) |  |

## `WorkflowConversion`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source | yes | `"conversation" \| "yaml" \| "graph"` |  |
| target | yes | `"yaml" \| "graph"` |  |
| session_id | no | [Id](#id) |  |
| through_message_id | no | [Id](#id) |  |
| yaml | no | `string` | minLength = 1 |
| document | no | [WorkflowDocument](#workflowdocument) |  |

## `WorkflowConversionJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"workflow_conversion"` |  |
| draft | yes | [WorkflowConversionResult](#workflowconversionresult) |  |
| usage | no | [Usage](#usage) |  |

## `WorkflowConversionResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| document | yes | [WorkflowDocument](#workflowdocument) or `null` |  |
| yaml | yes | `(string \| null)` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |
| inferred_dependencies | yes | `Array<string>` |  |
| requires_confirmation | yes | `true` |  |

## `WorkflowCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | yes | `string` | minLength = 1 |
| description | no | `string` |  |
| write_scope | yes | [WriteScope](#writescope) |  |
| document | yes | [WorkflowDocument](#workflowdocument) |  |
| enabled | no | `boolean` | default = false |

## `WorkflowDocument`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"zeek.workflow/1"` |  |
| id | yes | [Id](#id) |  |
| version | yes | `string` | minLength = 1 |
| $defs | no | Map to [JsonSchemaDocument](#jsonschemadocument) |  |
| input_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| output_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| state_schema | yes | [JsonSchemaDocument](#jsonschemadocument) |  |
| reducers | no | Map to [Reducer](#reducer) |  |
| nodes | yes | Map to [WorkflowNode](#workflownode) |  |
| edges | yes | [Edge](#edge) array |  |
| loops | no | [Loop](#loop) array |  |
| entry | yes | `string` | minLength = 1 |
| output_bindings | yes | Map to [Binding](#binding) |  |
| display | no | [JsonObject](#jsonobject) |  |
| initial_state | no | `{ [key: string]: unknown }` | Explicit initial user State. Must satisfy state_schema; schema defaults are not applied.<br>default = {} |

## `WorkflowNode`

Type [AgentNode](#agentnode) or [BranchNode](#branchnode) or [ApprovalNode](#approvalnode) or [McpToolNode](#mcptoolnode) or [SubgraphNode](#subgraphnode)

## `WorkflowNodeEvent`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | [Id](#id) |  |
| sequence | yes | `integer` | minimum = 1 |
| session_id | yes | [Id](#id) |  |
| turn_id | yes | [Id](#id) or `null` |  |
| run_id | yes | [Id](#id) |  |
| job_id | yes | [Id](#id) or `null` |  |
| generation | yes | `integer` | minimum = 1 |
| invocation_id | yes | [Id](#id) or `null` |  |
| attempt_id | yes | [Id](#id) or `null` |  |
| timestamp | yes | `string` | format = "date-time" |
| type | yes | `"workflow.node"` |  |
| payload | yes | [WorkflowNodeEventPayload](#workflownodeeventpayload) |  |

## `WorkflowNodeEventPayload`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workflow_version_id | yes | [Id](#id) |  |
| graph_path | yes | `Array<string>` |  |
| node_id | yes | `string` | minLength = 1 |
| native_task_id | yes | `string` | minLength = 1 |
| stage | yes | `"execute" \| "complete"` |  |
| status | yes | `"started" \| "completed" \| "waiting" \| "failed" \| "cancelled"` |  |

## `WorkflowPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Workflow](#workflow) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `WorkflowPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| name | no | `string` | minLength = 1 |
| description | no | `string` |  |
| enabled | no | `boolean` |  |

## `WorkflowRunCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| version_id | yes | [Id](#id) |  |
| session_id | yes | [Id](#id) |  |
| input | yes | [JsonObject](#jsonobject) |  |
| debug | no | `boolean` | default = false |
| busy_action | no | `"reject" \| "queue"` | default = "queue" |

## `WorkflowSource`

Type `({ "format": "json"; "document": Schemas["WorkflowDocument"] } \| { "format": "yaml"; "yaml": string })`

## `WorkflowValidation`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source | yes | [WorkflowSource](#workflowsource) |  |
| workspace_id | no | [Id](#id) or `null` |  |

## `WorkflowVersion`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| workflow_id | yes | [Id](#id) |  |
| document | yes | [WorkflowDocument](#workflowdocument) |  |
| document_digest | yes | [Digest](#digest) |  |
| compiled_graph_digest | yes | [Digest](#digest) |  |
| resource_digests | yes | Map to [Digest](#digest) |  |
| compiler_version | yes | `string` |  |

## `WorkflowVersionCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source | yes | [WorkflowSource](#workflowsource) |  |

## `WorkflowVersionPage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [WorkflowVersion](#workflowversion) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `WorkingCopy`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.<br>minLength = 1 |
| version | yes | `integer` | minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| workspace_id | yes | [Id](#id) |  |
| session_id | yes | [Id](#id) |  |
| root_path | yes | `string` |  |
| storage_mode | no | `"workspace"` | default = "workspace" |
| kind | yes | `"worktree" \| "snapshot"` |  |
| base_snapshot_id | yes | [Id](#id) |  |
| base_head | no | `(string \| null)` |  |
| status | yes | `"preparing" \| "ready" \| "failed" \| "unavailable"` |  |
| job_id | yes | [Id](#id) |  |
| captured_at | yes | `(string \| null)` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |
| capture_job_id | no | `(string \| null)` | default = null |
| initial_snapshot_id | no | `(string \| null)` | default = null |

## `WorkingCopyJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | no | `"working_copy"` | default = "working_copy" |
| working_copy_id | yes | `string` | minLength = 1 |
| snapshot_id | yes | `string` | minLength = 1 |
| root_path | yes | `string` | minLength = 1 |

## `WorkingCopySettings`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| max_file_bytes | no | `integer` | default = 67108864 · minimum = 1 |
| max_files | no | `integer` | default = 100000 · minimum = 1 |
| max_total_bytes | no | `integer` | default = 2147483648 · minimum = 1 |
| prepare_timeout_seconds | no | `integer` | default = 300 · minimum = 1 |
| capture_attempts | no | `integer` | default = 3 · minimum = 1 |
| max_diff_bytes | no | `integer` | default = 1048576 · minimum = 1 |
| max_diff_lines | no | `integer` | default = 10000 · minimum = 1 |
| exclude | no | `Array<string>` |  |
| include | no | `Array<string>` |  |

## `Workspace`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| description | no | `string` | default = "" · maxLength = 2048 |
| aliases | no | `Array<string>` | maxItems = 32 |
| modified_at | no | `(string \| null)` |  |
| id | yes | `string` | minLength = 1 |
| version | no | `integer` | default = 1 · minimum = 1 |
| created_at | yes | `string` | format = "date-time" |
| updated_at | yes | `string` | format = "date-time" |
| archived | no | `boolean` | default = false |
| deleted_at | no | `(string \| null)` | default = null |
| root_path | yes | `string` |  |
| name | yes | `string` |  |
| vcs_kind | yes | `"git" \| "none"` |  |
| configuration_version | no | `integer` | default = 1 · minimum = 1 |
| execution_backends | no | `Array<"trusted_local" \| "isolated">` |  |
| diagnostics | no | [Diagnostic](#diagnostic) array |  |

## `WorkspaceAvailability`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_id | yes | `string` | minLength = 1 |
| workspace_version | yes | `integer` | minimum = 1 |
| root_path | yes | `string` |  |
| status | yes | `"available" \| "missing" \| "inaccessible" \| "changed" \| "unknown"` |  |
| checked_at | yes | `string` | format = "date-time" |

## `WorkspaceConfigurationPatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| harness_mode | no | `"standard" \| "sim"` |  |
| model_ref | no | `(string \| null)` | default = null |
| execution_mode | no | `"trusted_local" \| "isolated"` |  |
| memory | no | [MemorySettings](#memorysettings) |  |
| search | no | [SearchSettings](#searchsettings) |  |
| context | no | [ContextSettings](#contextsettings) |  |
| reset_fields | no | `Array<string>` | Remove workspace overrides to inherit user settings; use paths such as memory.top_k.<br>maxItems = 32 |

## `WorkspaceCreate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| description | no | `string` | default = "" · maxLength = 2048 |
| aliases | no | `Array<string>` | maxItems = 32 |
| root_path | yes | `string` | minLength = 1 |
| name | no | `string` | minLength = 1 |

## `WorkspaceExport`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| selection | yes | `Array<"configuration" \| "sessions" \| "memories" \| "workflows" \| "skills" \| "agents">` | minItems = 1 · uniqueItems = true |

## `WorkspaceExportJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"workspace_export"` |  |
| artifact_id | yes | [Id](#id) |  |

## `WorkspaceGitChanges`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| workspace_id | yes | `string` |  |
| state | yes | `"ready" \| "not_repository"` |  |
| branch | no | `(string \| null)` |  |
| head | no | `(string \| null)` |  |
| revision | no | `(string \| null)` |  |
| files | no | [GitChangedFile](#gitchangedfile) array |  |
| total | no | `integer` | default = 0 · minimum = 0 |
| next_offset | no | `integer` or `null` |  |
| checked_at | yes | `string` | format = "date-time" |

## `WorkspaceImport`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| source_ref | yes | [SourceReference](#sourcereference) |  |
| selection | yes | `Array<"configuration" \| "sessions" \| "memories" \| "workflows" \| "skills" \| "agents">` | minItems = 1 · uniqueItems = true |
| conflict_policy | no | `"reject" \| "rename"` | default = "reject" |

## `WorkspaceImportJobResult`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"workspace_import"` |  |
| workspace_id | yes | [Id](#id) |  |
| imported_counts | yes | `{ [key: string]: number }` |  |
| diagnostics | yes | [Diagnostic](#diagnostic) array |  |

## `WorkspacePage`

Additional properties `true` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| items | yes | [Workspace](#workspace) array |  |
| next_cursor | yes | [Cursor](#cursor) or `null` |  |
| snapshot_cursor | yes | [Cursor](#cursor) |  |

## `WorkspacePatch`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| description | no | `string` | maxLength = 2048 |
| aliases | no | `Array<string>` | maxItems = 32 |
| name | no | `string` | minLength = 1 |
| archived | no | `boolean` |  |

## `WorkspacePreview`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| path | yes | `string` |  |
| kind | yes | `"directory" \| "text" \| "image" \| "binary"` |  |
| entries | no | [WorkspacePreviewEntry](#workspacepreviewentry) array |  |
| next_offset | no | `integer` or `null` |  |
| text | no | `(string \| null)` |  |
| page | no | [ChangeTextPage](#changetextpage) or `null` |  |
| media_type | no | `(string \| null)` |  |
| content_base64 | no | `(string \| null)` |  |
| byte_length | no | `integer` | default = 0 |
| truncated | no | `boolean` | default = false |

## `WorkspacePreviewEntry`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| path | yes | `string` |  |
| kind | yes | `"directory" \| "file"` |  |

## `WorkspaceReassociate`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| root_path | yes | `string` | minLength = 1 |

## `WorkspaceRegistrationJobResult`

Additional properties `false` · Conditions none

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| kind | yes | `"workspace_registration"` |  |
| outcome | yes | `"registered" \| "created" \| "reused"` |  |
| root_path | yes | `string` | minLength = 1 |
| workspace_id | yes | [Id](#id) |  |
| source_input_id | yes | [Id](#id) |  |

## `WriteScope`

Additional properties `false` · Conditions allOf

| Field | Required | Type | Description and constraints |
|---|---|---|---|
| scope | yes | `"user" \| "workspace"` |  |
| workspace_id | no | [Id](#id) or `null` |  |

</details>

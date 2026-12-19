---
status: current
reviewed: 2026-10-28
---

# CoreService API model reference

Generated from OpenAPI 1.0.0-rc.187; 546 models. Do not edit this generated reference.

Fields, required flags, types, defaults and constraints below come from the current [machine contract](openapi/openapi.json). `Schemas["Name"]` refers to the matching model heading. Full conditional/union rules remain authoritative in JSON/YAML; this table is a reading aid, not a second validation schema.

Usage rules: [API reference](api-reference.md), [operations](operations.md), [SSE](api-events.md), [single execution policy](single-execution.md). The earlier annotated field guide is preserved as [historical evidence](../../archive/history/contracts/api-models-annotated.md).

## CoordinationMemory

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | minLength: 1 |
| version | no | `number` | default: 1; minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| scope | no | `"user"` | default: "user" |
| scope_id | yes | `string` | minLength: 1 |
| content | yes | `string` |  |
| category | yes | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| confidence | yes | `number` | minimum: 0; maximum: 1 |
| source_ids | yes | `Array<string>` |  |
| source_digest | no | `(string \| null)` |  |
| never_forget | yes | `boolean` |  |
| status | yes | `"active" \| "superseded" \| "expired"` |  |
| supersedes | no | `(string \| null)` |  |
| basis | yes | `Schemas["CoordinationMemoryBasis"]` |  |
| source_available | no | `boolean` | default: true |

## CoordinationMemoryBasis

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength: 1 |
| input_id | yes | `string` | minLength: 1 |
| input_revision | yes | `number` | minimum: 1 |
| input_digest | yes | `string` | minLength: 1 |
| start_offset | yes | `number` | minimum: 0 |
| end_offset | yes | `number` | minimum: 1 |
| strength | yes | `"user_statement" \| "user_correction" \| "inferred_experience" \| "confirmed_experience"` |  |
| policy_revision | no | `(number \| null)` |  |
| report | no | `(Schemas["HyperReportReference"] \| null)` |  |

## CoordinationMemoryPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1 |
| items | yes | `Array<Schemas["CoordinationMemory"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## CoordinationMemoryReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | minLength: 1 |
| version | yes | `number` | minimum: 1 |
| supersedes | no | `(string \| null)` |  |

## CoordinationMemoryRevision

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1 |
| content | yes | `string` | minLength: 1 |

## HyperContextSource

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| has_planning_passages | no | `boolean` | default: false |
| kind | yes | `"user_input" \| "workspace_report" \| "delivery" \| "file_handoff" \| "requirement" \| "work_item" \| "memory"` |  |
| resource_id | yes | `string` |  |
| version | yes | `number` | minimum: 1 |
| digest | yes | `string` |  |
| policy_revision | yes | `number` | minimum: 1 |
| included | yes | `boolean` |  |
| available | no | `boolean` | default: true |
| projection_digest | no | `(string \| null)` |  |
| label | no | `(string \| null)` |  |
| input_id | no | `(string \| null)` |  |
| input_revision | no | `(number \| null)` |  |
| input_digest | no | `(string \| null)` |  |
| start_offset | no | `(number \| null)` |  |
| end_offset | no | `(number \| null)` |  |
| report | no | `(Schemas["HyperReportReference"] \| null)` |  |
| retrieval_method | no | `("keyword" \| "semantic" \| null)` |  |

## HyperRestoreFile

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| path | yes | `string` |  |
| backup | yes | `(Schemas["HyperRestoreFileVersion"] \| null)` |  |
| last_known | yes | `(Schemas["HyperRestoreFileVersion"] \| null)` |  |
| current_state | no | `("matches" \| "changed" \| "missing" \| "unavailable" \| null)` | default: null |

## HyperRestoreFileVersion

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| receipt_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |
| digest | yes | `(string \| null)` |  |

## HyperRestoreFilePage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperRestoreFile"]>` |  |
| next_cursor | no | `(string \| null)` | default: null |

## HyperRestoreReview

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| database_epoch | yes | `string` |  |
| restore_id | yes | `string` |  |
| restored_at | yes | `string` | format: "date-time" |
| review_digest | yes | `(string \| null)` |  |
| comparison | yes | `"matched" \| "original_unavailable" \| "different_lineage" \| "objective_unavailable" \| "legacy_report"` |  |
| eligibility | yes | `"new_instruction_allowed" \| "stopped" \| "history_unavailable" \| "execution_recorded" \| "unknown_effects" \| "workspace_changed" \| "scope_changed" \| "requires_reconciliation" \| "dependency_review_required" \| "partially_readmitted" \| "readmitted"` |  |
| backup_intent | yes | `("active" \| "paused" \| "stopped" \| null)` |  |
| last_known_intent | yes | `("active" \| "paused" \| "stopped" \| null)` |  |
| backup_input_revision | yes | `(number \| null)` |  |
| last_known_input_revision | yes | `(number \| null)` |  |
| task_count | yes | `number` | minimum: 0 |
| items | no | `Array<Schemas["HyperRestoreTaskReview"]>` |  |
| next_cursor | no | `(string \| null)` | default: null |

## HyperRestoreTaskReview

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| backup | yes | `(Schemas["HyperRestoreTaskFacts"] \| null)` |  |
| last_known | yes | `(Schemas["HyperRestoreTaskFacts"] \| null)` |  |
| reason | yes | `"new_instruction_allowed" \| "stopped" \| "history_unavailable" \| "execution_recorded" \| "unknown_effects" \| "workspace_changed" \| "scope_changed" \| "requires_reconciliation" \| "dependency_review_required" \| "partially_readmitted" \| "readmitted"` |  |
| file_count | no | `number` | default: 0; minimum: 0 |
| permission_ceiling | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` | default: null |
| continued_input_id | no | `(string \| null)` | default: null |

## HyperRestoreTaskFacts

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| workspace_root | yes | `string` |  |
| workspace_binding | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| workspace_available | yes | `boolean` |  |
| outcome | yes | `string` |  |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| management_state | yes | `string` |  |
| dispatch_state | yes | `string` |  |
| closure | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| scope_digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| session_id | no | `(string \| null)` | default: null |
| run_id | no | `(string \| null)` | default: null |
| run_status | no | `(string \| null)` | default: null |
| generation | no | `(number \| null)` | default: null |
| run_count | yes | `number` | minimum: 0 |
| succeeded_operations | yes | `number` | minimum: 0 |
| unsettled_operations | yes | `number` | minimum: 0 |
| unsettled_operation_id | no | `(string \| null)` | default: null |
| published_files | yes | `number` | minimum: 0 |
| execution_recorded | yes | `boolean` |  |

## HyperResumeRequest

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| restore_review | no | `(Schemas["HyperRestoreDecision"] \| null)` | default: null |

## HyperRestoreDecision

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| restore_id | yes | `string` | minLength: 1 |
| review_digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| remaining_instruction | yes | `string` | minLength: 1 |
| task_id | no | `(string \| null)` | default: null |
| permission_level | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` | default: null |

## HyperMemoryRetrieval

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| provider_id | yes | `string` |  |
| model | yes | `string` |  |
| status | yes | `"searched" \| "unavailable" \| "source_changed"` |  |
| indexed_items | no | `number` | default: 0; minimum: 0 |
| semantic_hits | no | `number` | default: 0; minimum: 0 |
| elapsed_ms | no | `number` | default: 0; minimum: 0 |
| usage | no | `Schemas["Usage"]` |  |

## HyperContextDecision

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| provider_id | yes | `string` |  |
| endpoint_ref | yes | `string` |  |
| id | yes | `string` |  |
| decision_id | yes | `string` |  |
| job_id | yes | `string` |  |
| kind | yes | `"planning" \| "report_review"` |  |
| model_ref | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| requirements_revision | yes | `number` | minimum: 1 |
| control_epoch | yes | `number` | minimum: 1 |
| context_epoch | yes | `number` | minimum: 1 |
| source_count | yes | `number` | minimum: 0 |
| prepared_at | yes | `string` | format: "date-time" |

## HyperObjectiveContext

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| database_epoch | yes | `string` |  |
| context_epoch | yes | `number` | minimum: 1 |
| items | yes | `Array<Schemas["HyperContextDecision"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperContextSources

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperContextSource"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperContextClearReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| context_epoch | yes | `number` | minimum: 1 |
| restarted_decisions | yes | `number` | minimum: 0 |

## HyperContextEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength: 1 |
| decision_id | yes | `string` | minLength: 1 |
| context_epoch | yes | `number` | minimum: 1 |

## HyperContextEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"hyper.context.recorded"` |  |
| payload | yes | `Schemas["HyperContextEventPayload"]` |  |

## HyperEpochRequest

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |

## HyperExecutionPreferences

Receiver preferences, independently of authorization and the coordinator model.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default: null |
| model_ref | no | `(string \| null)` |  |
| reasoning_effort | no | `(string \| null)` |  |
| permission_level | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| verification_strategy | no | `("standard" \| "goal" \| null)` | default: null |

## HyperInputDelivery

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| continue_from | no | `(Schemas["HyperReportReference"] \| null)` |  |
| work_item_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| outcome | yes | `string` |  |
| session_id | yes | `(string \| null)` |  |
| state | yes | `"pending" \| "held" \| "delivered" \| "cancelled" \| "superseded"` |  |
| reason | no | `(string \| null)` |  |

## HyperInputPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperInputSummary"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperInputReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| input_id | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| version | yes | `number` | minimum: 1 |

## HyperInputSubmit

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| reply_to | no | `(Schemas["HyperMessageQuote"] \| null)` | Optional quote for a conversation message. The server validates its source in the same conversation. |
| interpretation | no | `("conversation" \| null)` |  |
| continue_from | no | `(Schemas["HyperReportReference"] \| null)` |  |
| file_handoffs | no | `Array<Schemas["HyperFileHandoff"]>` |  |
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| text | yes | `string` | minLength: 1 |
| execution_settings | no | `(Schemas["HyperExecutionPreferences"] \| null)` |  |
| new_task_settings | no | `(Schemas["HyperExecutionPreferences"] \| null)` | Settings for a new objective delegated from a conversation message. Requires conversation interpretation and is mutually exclusive with execution_settings. |

## HyperFileHandoff

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| producer_workspace_id | yes | `string` | minLength: 1 |
| recipient_workspace_id | yes | `string` | minLength: 1 |
| path | yes | `string` | minLength: 1 |
| required_result | no | `(string \| null)` |  |

## HyperFileHandoffState

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| producer_workspace_id | yes | `string` | minLength: 1 |
| recipient_workspace_id | yes | `string` | minLength: 1 |
| path | yes | `string` | minLength: 1 |
| required_result | no | `(string \| null)` | default: null |
| id | yes | `string` | minLength: 1 |
| version | yes | `number` | minimum: 1 |
| status | yes | `"active" \| "revoked" \| "review_required" \| "superseded"` |  |
| producer_name | yes | `string` |  |
| recipient_name | yes | `string` |  |

## HyperHandoffReference

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | minLength: 1 |
| path | yes | `string` | minLength: 1 |
| digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| publication_version | yes | `number` | minimum: 1 |

## HyperHandoffFileSource

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_id | yes | `string` | minLength: 1 |
| session_id | yes | `string` | minLength: 1 |
| run_id | yes | `string` | minLength: 1 |
| generation | yes | `number` | minimum: 1 |
| message_id | yes | `string` | minLength: 1 |
| path | yes | `string` | minLength: 1 |
| digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| revalidated | yes | `boolean` |  |

## HyperProgressHighlight

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| outcome | yes | `string` |  |
| activity | yes | `string` |  |

## HyperProgressSnapshot

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| captured_at | yes | `string` | format: "date-time" |
| plan_revision | yes | `number` | minimum: 1 |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| closure | yes | `"open" \| "completed"` |  |
| review_required | yes | `boolean` |  |
| unassigned_required | yes | `number` | minimum: 0 |
| activities | yes | `{ [key: string]: number }` |  |
| highlights | no | `Array<Schemas["HyperProgressHighlight"]>` |  |
| delivery_id | no | `(string \| null)` |  |
| delivery_revision | no | `(number \| null)` |  |
| verified_count | no | `(number \| null)` |  |

## HyperReviewAdvice

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| summary | yes | `string` | minLength: 1 |
| next_steps | yes | `Array<string>` |  |
| source_numbers | yes | `Array<number>` | minItems: 1 |

## HyperReportReference

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | yes | `number` | minimum: 1 |
| digest | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| task_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |

## HyperWorkspaceReport

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_purpose | no | `(string \| null)` |  |
| id | yes | `string` |  |
| kind | yes | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | yes | `number` | minimum: 1 |
| digest | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| task_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |
| summary | yes | `string` |  |
| created_at | yes | `string` | format: "date-time" |
| review_id | no | `(string \| null)` |  |

## HyperWorkspaceReportPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperWorkspaceReport"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperInquiryReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| fallback | no | `(Schemas["HyperModelFallback"] \| null)` |  |
| responded_at | no | `(string \| null)` |  |
| dependency_changes | no | `Array<Schemas["HyperDependencyChange"]>` |  |
| assignments | no | `Array<Schemas["HyperAcceptanceAssignment"]>` |  |
| id | yes | `string` |  |
| kind | yes | `"status" \| "review"` |  |
| snapshot | yes | `Schemas["HyperProgressSnapshot"]` |  |
| status | yes | `"recorded" \| "queued" \| "running" \| "answered" \| "blocked" \| "superseded"` |  |
| model_ref | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| analysis | no | `(Schemas["HyperReviewAdvice"] \| null)` |  |
| sources | no | `Array<Schemas["HyperReportReference"]>` |  |

## HyperAcceptanceAssignment

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| requirement_id | yes | `string` |  |
| text | yes | `string` |  |
| owner_task_id | yes | `string` |  |
| owner_outcome | yes | `string` |  |
| owner_workspace_name | yes | `string` |  |
| participant_task_ids | yes | `Array<string>` |  |
| source_report_id | yes | `string` |  |
| previous_owner | no | `(Schemas["HyperRequirementParticipant"] \| null)` |  |

## HyperDependencyChange

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| edge_id | yes | `string` |  |
| rule_id | yes | `string` |  |
| required_result | yes | `string` |  |
| supplier | yes | `Schemas["HyperRequirementParticipant"]` |  |
| recipient | yes | `Schemas["HyperRequirementParticipant"]` |  |
| previous_supplier | no | `(Schemas["HyperRequirementParticipant"] \| null)` |  |
| previous_edge_id | no | `(string \| null)` |  |
| source_report_id | yes | `string` |  |
| source_report | no | `(Schemas["HyperReportReference"] \| null)` |  |

## HyperReviewJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| fallback | no | `(Schemas["HyperModelFallback"] \| null)` |  |
| memory_retrieval | no | `(Schemas["HyperMemoryRetrieval"] \| null)` |  |
| kind | no | `"hyper_review"` | default: "hyper_review" |
| objective_id | yes | `string` | minLength: 1 |
| review_id | yes | `string` | minLength: 1 |
| model_ref | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| usage | no | `Schemas["Usage"]` |  |

## HyperExperienceJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | no | `"hyper_experience"` | default: "hyper_experience" |
| report_id | yes | `string` | minLength: 1 |
| proposed | no | `number` | default: 0; minimum: 0 |
| reason | no | `(string \| null)` | default: null |
| usage | no | `Schemas["Usage"]` |  |

## HyperInputSummary

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| reply_to | no | `(Schemas["HyperMessageQuote"] \| null)` |  |
| reporting | no | `(Schemas["HyperDeliveryReporting"] \| null)` | default: null |
| additional_targets_plan_revision | no | `(number \| null)` | Active plan extended by this original user input. |
| workspace_registrations | no | `Array<Schemas["HyperWorkspaceRegistrationState"]>` |  |
| profile_edit | no | `(Schemas["HyperProfileEdit"] \| null)` |  |
| inquiry | no | `(Schemas["HyperInquiryReceipt"] \| null)` |  |
| id | yes | `string` |  |
| issuer_kind | yes | `"user" \| "coordinator"` |  |
| text | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| delivery_state | yes | `string` |  |
| deliveries | no | `Array<Schemas["HyperInputDelivery"]>` |  |
| setting_changes | no | `Array<Schemas["HyperTaskSettingsReceipt"]>` | Work-item configuration decisions recorded at the time of this user message. |
| completions | no | `Array<Schemas["HyperFinalNotice"]>` |  |
| execution_settings | yes | `(Schemas["HyperExecutionPreferences"] \| null)` |  |
| file_handoffs | no | `Array<Schemas["HyperFileHandoffState"]>` |  |
| created_at | yes | `string` | format: "date-time" |
| planning | no | `(Schemas["HyperPlanningReceipt"] \| null)` |  |

## HyperConversationReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| conversation_id | yes | `string` | minLength: 1 |
| turn_id | yes | `string` | minLength: 1 |

## HyperConversationTurn

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| planning | no | `(Schemas["HyperPlanningReceipt"] \| null)` | Summary only, when requested, available and visible in the original objective. |
| workspace_registrations | no | `Array<Schemas["HyperWorkspaceRegistrationState"]>` | Directory operations from this user input, in creation order. |
| reply_to | no | `(Schemas["HyperMessageQuote"] \| null)` |  |
| id | yes | `string` | minLength: 1 |
| conversation_id | yes | `string` | minLength: 1 |
| text | yes | `string` |  |
| status | yes | `"pending" \| "reply" \| "clarify" \| "delegated" \| "failed"` |  |
| created_at | yes | `string` | format: "date-time" |
| responded_at | no | `(string \| null)` |  |
| reply | no | `(string \| null)` |  |
| model_ref | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| objective_id | no | `(string \| null)` |  |
| input_id | no | `(string \| null)` |  |
| activity | no | `("queued" \| "running" \| "cancelling" \| null)` |  |

## HyperMessageQuote

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| message_id | yes | `string` | minLength: 1; maxLength: 256 |
| excerpt | yes | `string` | minLength: 1; maxLength: 240 |
| objective_id | no | `(string \| null)` | Source objective resolved by the server. Omitted for conversation-only messages. |
| source_task_id | no | `(string \| null)` | Workspace work item resolved by the server for a progress report. |

## HyperConversationTurnPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperConversationTurn"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperConversationInput

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| planning | no | `(Schemas["HyperPlanningReceipt"] \| null)` | Summary only, when requested, available and visible in the original objective. |
| workspace_registrations | no | `Array<Schemas["HyperWorkspaceRegistrationState"]>` | Directory operations from this user input, in creation order. |
| id | yes | `string` | minLength: 1 |
| objective_id | yes | `string` | minLength: 1 |
| text | yes | `string` |  |
| created_at | yes | `string` | format: "date-time" |
| inquiry | no | `(Schemas["HyperInquiryReceipt"] \| null)` |  |

## HyperConversationInputPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperConversationInput"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperConversationJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | no | `"hyper_conversation"` | default: "hyper_conversation" |
| turn_id | yes | `string` | minLength: 1 |
| model_ref | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| fallback | no | `(Schemas["HyperModelFallback"] \| null)` |  |
| usage | no | `Schemas["Usage"]` |  |

## HyperConversationEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| conversation_id | yes | `string` | minLength: 1 |
| deleted | no | `boolean` | True when the conversation and its goals have been removed from coordination. |

## HyperConversationEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"hyper.conversation.changed"` |  |
| payload | yes | `Schemas["HyperConversationEventPayload"]` |  |

## HyperConversation

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| topic | no | `(string \| null)` | Short current subject, available with include_activity. |
| unread | no | `(Array<Schemas["HyperUnreadMessages"]> \| null)` | Unread scopes, newest first. Available with include_activity. |
| id | yes | `string` |  |
| title | yes | `string` |  |
| latest_objective_id | yes | `(string \| null)` |  |
| objective_count | yes | `number` | minimum: 0 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |

## HyperConversationRead

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| objective_id | no | `(string \| null)` |  |
| token | yes | `string` | minLength: 1; maxLength: 128 |

## HyperUnreadMessages

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `(string \| null)` |  |
| message_id | yes | `string` |  |
| revision | yes | `number` | minimum: 1 |
| changed_at | yes | `string` | format: "date-time" |
| token | yes | `string` |  |

## HyperConversationPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperConversation"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperObjectiveDetail

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| synthesis | no | `(Schemas["HyperSynthesis"] \| null)` |  |
| conversation_id | no | `(string \| null)` |  |
| directory_status | no | `("queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "created" \| "registered" \| "reused" \| null)` |  |
| restore_id | no | `(string \| null)` |  |
| has_reviewed_tasks | no | `boolean` | default: false |
| id | yes | `string` |  |
| title | yes | `string` |  |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| closure | yes | `string` |  |
| review_required | yes | `boolean` |  |
| input_revision | yes | `number` | minimum: 1 |
| requirements_revision | yes | `number` | minimum: 1 |
| context_epoch | yes | `number` | minimum: 1 |
| control_epoch | yes | `number` | minimum: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| completion | no | `(Schemas["HyperFinalNotice"] \| null)` |  |
| unassigned_required | yes | `number` | minimum: 0 |
| work_item_count | yes | `number` | minimum: 0 |
| planning | no | `(Schemas["HyperPlanningReceipt"] \| null)` |  |

## HyperObjectivePage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperObjectiveSummary"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperObjectiveSummary

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| conversation_id | no | `(string \| null)` |  |
| directory_status | no | `("queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "created" \| "registered" \| "reused" \| null)` |  |
| id | yes | `string` |  |
| title | yes | `string` |  |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| closure | yes | `string` |  |
| review_required | yes | `boolean` |  |
| input_revision | yes | `number` | minimum: 1 |
| requirements_revision | yes | `number` | minimum: 1 |
| context_epoch | yes | `number` | minimum: 1 |
| control_epoch | yes | `number` | minimum: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |

## HyperModelPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| enabled | no | `boolean` |  |
| dispatch_enabled | no | `boolean` |  |
| max_active_work_items | no | `number` | minimum: 1 |
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| coordinator_model_ref | no | `(string \| null)` |  |

## HyperSourceAssignment

Bind an exact passage of a user input to responsibility in this plan.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| input_revision | yes | `number` | minimum: 1 |
| quote | yes | `string` | minLength: 1 |
| occurrence | no | `(number \| null)` |  |
| owner_index | yes | `(number \| null)` |  |
| participant_indices | yes | `Array<number>` |  |

## HyperRequirementParticipant

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| outcome | yes | `string` |  |
| task_id | yes | `(string \| null)` |  |
| workspace_id | yes | `(string \| null)` |  |
| workspace_name | yes | `(string \| null)` |  |

## HyperServiceVersion

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| handoff_id | yes | `string` |  |
| producer_task_id | yes | `string` |  |
| publication_id | yes | `string` |  |
| publication_version | yes | `number` | minimum: 1 |
| digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| path | yes | `string` |  |
| receipt_id | yes | `string` |  |
| upstream | no | `Array<Schemas["HyperSourceVersion"]>` |  |

## HyperServiceExchange

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| sequence | yes | `number` | minimum: 1 |
| method | yes | `"GET" \| "POST" \| "PUT" \| "PATCH"` |  |
| path_digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| request_digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| response_digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| status | yes | `number` | minimum: 200; maximum: 599 |
| started_step | yes | `number` | minimum: 0 |
| settled_step | yes | `number` | minimum: 0 |

## HyperJointCheck

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| value_confirmed | no | `boolean` | default: false |
| resource_confirmed | no | `boolean` | default: false |
| requirement | yes | `string` |  |
| browser_step | yes | `number` | minimum: 0 |
| status | yes | `"passed" \| "failed"` |  |
| write | yes | `Schemas["HyperServiceExchange"]` |  |
| read | yes | `Schemas["HyperServiceExchange"]` |  |

## HyperBrowserObservation

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source | yes | `Schemas["HyperServiceVersion"]` |  |
| service_entry | yes | `string` |  |
| page_digest | yes | `(string \| null)` |  |
| mount | yes | `string` |  |
| checks | yes | `Array<Schemas["HyperJointCheck"]>` |  |

## HyperJointAttempt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |
| process_id | yes | `string` |  |
| operation_id | yes | `string` |  |
| snapshot_id | yes | `string` |  |
| snapshot_digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| report_artifact_id | yes | `string` |  |
| page_digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| source | yes | `Schemas["HyperServiceVersion"]` |  |
| check | yes | `Schemas["HyperJointCheck"]` |  |

## HyperJointAttemptPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperJointAttempt"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperFinalReport

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| process_id | yes | `string` |  |
| artifact_id | yes | `string` |  |

## HyperFinalNotice

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| synthesis | no | `(Schemas["HyperSynthesis"] \| null)` |  |
| reporting | no | `(Schemas["HyperDeliveryReporting"] \| null)` | default: null |
| id | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| requirements_revision | yes | `number` | minimum: 1 |
| outcome_count | yes | `number` | minimum: 1 |
| unverified_optional_count | no | `number` | default: 0; minimum: 0 |
| published_at | yes | `string` | format: "date-time" |
| joint_reports | no | `Array<Schemas["HyperFinalReport"]>` |  |

## HyperSynthesis

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| assessment_digest | no | `(string \| null)` | default: null |
| requirements | yes | `Array<string>` |  |
| status | yes | `"awaiting_evidence" \| "reviewing" \| "blocked" \| "verified"` |  |
| reason | no | `(string \| null)` | default: null |
| summary | no | `(string \| null)` | default: null |
| next_steps | no | `Array<string>` |  |
| citations | no | `Array<Schemas["SynthesisCitation"]>` |  |
| workspace_assessments | no | `Array<Schemas["HyperSettledWorkspace"]>` |  |

## HyperSettledWorkspace

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| status | yes | `"completed" \| "incomplete" \| "not_applicable" \| "failed" \| "cancelled" \| "unavailable"` |  |
| blocker | no | `(string \| null)` | default: null |
| result | no | `(Schemas["HyperProgressReportPreview"] \| null)` | default: null |

## SynthesisCitation

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source | yes | `Schemas["HyperReportReference"]` |  |
| quote | yes | `string` | minLength: 1 |
| claim_numbers | no | `Array<number>` |  |

## HyperDeliveryReporting

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| synthesis | no | `Array<string>` |  |
| fields | no | `Array<"outcomes" \| "versions" \| "verification" \| "limitations">` |  |
| notes | no | `Array<string>` |  |

## HyperDeliveryOutcome

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| peer_evidence | no | `Array<Schemas["HyperWorkspaceEvidence"]>` | Other workspaces' current, individually verified replies to this exact requirement. |
| synthesis | no | `(Schemas["HyperSynthesis"] \| null)` |  |
| joint_check | no | `(Schemas["HyperJointCheck"] \| null)` |  |
| id | yes | `string` |  |
| requirement | yes | `string` |  |
| required | no | `boolean` | default: true |
| state | yes | `"local_verified" \| "joint_verified" \| "evidence_stale" \| "review_required" \| "optional_not_delivered" \| "coordinator_verified"` |  |
| reply | no | `(Schemas["HyperReportReference"] \| null)` | default: null |
| check | no | `(string \| null)` | default: null |
| verification_summary | no | `(string \| null)` | default: null |
| source_citations_verified | no | `boolean` | default: false |
| snapshot_digest | no | `(string \| null)` | default: null |
| process_ids | no | `Array<string>` |  |
| file_version | no | `(Schemas["HyperSourceVersion"] \| null)` | default: null |

## HyperDeliveryOutcomePage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperDeliveryOutcome"]>` |  |
| next_cursor | yes | `(string \| null)` |  |

## HyperSourceVersion

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| handoff_id | yes | `string` |  |
| producer_task_id | yes | `string` |  |
| publication_id | yes | `string` |  |
| publication_version | yes | `number` | minimum: 1 |
| digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| path | yes | `string` |  |

## HyperRequirement

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| separate_acceptance | no | `boolean` | Each listed workspace is separately responsible for accepting this requirement.; default: false |
| peer_evidence | no | `Array<Schemas["HyperWorkspaceEvidence"]>` | Other workspaces' individual replies, present only while all required evidence is current. |
| last_joint_attempt | no | `(Schemas["HyperJointAttempt"] \| null)` |  |
| id | yes | `string` |  |
| source_input_id | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| start | yes | `number` | minimum: 0 |
| end | yes | `number` | minimum: 1 |
| text | yes | `string` |  |
| required | no | `boolean` | default: true |
| owner_task_id | yes | `(string \| null)` |  |
| participants | yes | `Array<Schemas["HyperRequirementParticipant"]>` |  |
| state | yes | `"unassigned" \| "awaiting_workspace" \| "awaiting_evidence" \| "joint_evidence_required" \| "local_verified" \| "joint_verified" \| "evidence_stale" \| "review_required" \| "replaced"` |  |
| replacement_input_id | no | `(string \| null)` |  |
| replacement_input_revision | no | `(number \| null)` |  |
| evidence | no | `(Schemas["HyperRequirementEvidence"] \| null)` |  |

## HyperRequirementPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperRequirement"]>` |  |
| next_cursor | yes | `(string \| null)` |  |

## HyperRequirementEvidence

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| session_id | no | `(string \| null)` | Owning session resolved with the current reply, version, and verification snapshot.; default: null |
| summary_digest | no | `(string \| null)` | default: null |
| joint | no | `(Schemas["HyperJointAttempt"] \| null)` |  |
| task_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |
| snapshot_id | yes | `string` |  |
| snapshot_digest | yes | `string` |  |
| message_id | yes | `string` |  |
| message_version | yes | `number` | minimum: 1 |
| message_digest | yes | `string` |  |
| check | yes | `string` |  |
| process_ids | yes | `Array<string>` |  |

## HyperPlan

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| summary | yes | `string` | minLength: 1 |
| proposals | yes | `Array<Schemas["HyperProposal"]>` | minItems: 1 |
| dependencies | no | `(Array<Schemas["HyperPlanDependency"]> \| null)` |  |
| source_assignments | no | `(Array<Schemas["HyperSourceAssignment"]> \| null)` |  |

## HyperProposal

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| outcome | yes | `string` | minLength: 1 |
| workspace_reference | yes | `(string \| null)` |  |

## HyperPlanningReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| fallback | no | `(Schemas["HyperModelFallback"] \| null)` |  |
| responded_at | no | `(string \| null)` |  |
| input_revision | yes | `number` | minimum: 1 |
| status | yes | `"queued" \| "planning" \| "proposed" \| "blocked" \| "held" \| "cancelled" \| "superseded"` |  |
| job_id | yes | `(string \| null)` |  |
| model_ref | yes | `(string \| null)` |  |
| provider_name | no | `(string \| null)` |  |
| reason | no | `(string \| null)` |  |
| plan | no | `(Schemas["HyperPlan"] \| null)` |  |
| summary | no | `(string \| null)` |  |

## HyperModelFallback

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| from_model_ref | yes | `string` | minLength: 1 |
| model_ref | yes | `string` | minLength: 1 |
| provider_id | yes | `string` | minLength: 1 |
| provider_name | no | `(string \| null)` |  |
| endpoint_ref | yes | `string` | minLength: 1 |
| reason | yes | `string` | minLength: 1 |

## ApprovalContinuationJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | no | `"approval_continuation"` | default: "approval_continuation" |
| run_id | yes | `string` | minLength: 1 |
| generation | yes | `number` | minimum: 1 |
| checkpoint_id | yes | `string` | minLength: 1 |
| approval_id | yes | `string` | minLength: 1 |
| approval_version | yes | `number` | minimum: 1 |

## HyperCoordinationJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| fallback | no | `(Schemas["HyperModelFallback"] \| null)` |  |
| history_window | no | `(Schemas["HyperPlanningWindow"] \| null)` |  |
| memory_retrieval | no | `(Schemas["HyperMemoryRetrieval"] \| null)` |  |
| kind | no | `"hyper_coordination"` | default: "hyper_coordination" |
| objective_id | yes | `string` | minLength: 1 |
| input_revision | yes | `number` | minimum: 1 |
| model_ref | no | `(string \| null)` |  |
| plan | no | `(Schemas["HyperPlan"] \| null)` |  |
| reason | no | `(string \| null)` |  |
| source_refs | no | `Array<string>` |  |
| usage | no | `Schemas["Usage"]` |  |

## HyperState

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| coordinator_id | no | `"hyperagent"` | default: "hyperagent" |
| database_epoch | yes | `string` |  |
| dispatch_enabled | yes | `boolean` |  |
| enabled | no | `boolean` | default: true |
| max_active_work_items | no | `number` | default: 5; minimum: 1 |
| config_revision | yes | `number` | minimum: 1 |
| coordinator_model_ref | yes | `(string \| null)` |  |
| effective_model_ref | yes | `(string \| null)` |  |
| model_source | yes | `"explicit" \| "user_default"` |  |
| model_status | yes | `"ready" \| "unconfigured" \| "unavailable"` |  |
| model_reason | no | `(string \| null)` |  |
| effective_from | no | `"next_accepted_coordination_job"` | default: "next_accepted_coordination_job" |
| startup_recovery | no | `(Schemas["StartupRecoveryProgress"] \| null)` | default: null |
| capacity | no | `(Schemas["HyperExecutionCapacity"] \| null)` | Live on GET. Mutation replay can return a historical snapshot. |

## HyperExecutionCapacity

All objectives and ordinary sessions share these service slots. Queued managed reservations count once.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| service_limit | yes | `number` | minimum: 1 |
| managed_limit | yes | `number` | Effective managed limit after applying the service limit.; minimum: 1 |
| foreground_active | yes | `number` | minimum: 0 |
| managed_executing | yes | `number` | Includes unsettled work that still holds a slot.; minimum: 0 |
| managed_reserved | yes | `number` | minimum: 0 |
| available | yes | `number` | Capacity for additional managed admissions under both limits.; minimum: 0 |

## HyperDispatchEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength: 1 |
| task_id | yes | `string` | minLength: 1 |
| state | yes | `"leased" \| "released"` |  |

## HyperDispatchEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"hyper.dispatch.changed"` |  |
| payload | yes | `Schemas["HyperDispatchEventPayload"]` |  |

## StartupRecoveryProgress

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| phase | yes | `"checking" \| "completed"` |  |
| total | yes | `number` | minimum: 0 |
| remaining | yes | `number` | minimum: 0 |
| needs_review | yes | `number` | minimum: 0 |

## HyperObjectiveEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength: 1 |
| version | yes | `number` | minimum: 1 |
| intent | no | `"active" \| "paused" \| "stopped"` |  |

## HyperObjectiveEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"hyper.objective.changed"` |  |
| payload | yes | `Schemas["HyperObjectiveEventPayload"]` |  |

## HyperInputEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` | minLength: 1 |
| version | yes | `number` | minimum: 1 |
| input_id | yes | `string` | minLength: 1 |
| input_revision | yes | `number` | minimum: 1 |

## HyperInputEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"hyper.input.changed"` |  |
| payload | yes | `Schemas["HyperInputEventPayload"]` |  |

## HyperTargetAnswer

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| text | yes | `string` | minLength: 1 |

## HyperWorkspaceRegistration

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1 |
| source_input_id | yes | `Schemas["Id"]` |  |
| root_path | yes | `string` | minLength: 1; maxLength: 32767 |
| base_path | no | `(string \| null)` |  |
| create_directory | no | `boolean` | default: false |

## WorkspaceRegistrationJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"workspace_registration"` |  |
| outcome | yes | `"registered" \| "created" \| "reused"` |  |
| root_path | yes | `string` | minLength: 1 |
| workspace_id | yes | `Schemas["Id"]` |  |
| source_input_id | yes | `Schemas["Id"]` |  |

## HyperWorkspaceRegistrationState

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| root_path | yes | `string` | minLength: 1 |
| status | yes | `"queued" \| "running" \| "cancelling" \| "cancelled" \| "failed" \| "recovery_required" \| "succeeded"` |  |
| job_id | no | `(Schemas["Id"] \| null)` |  |
| outcome | no | `("registered" \| "created" \| "reused" \| null)` |  |
| workspace_id | no | `(Schemas["Id"] \| null)` |  |
| reason | no | `(string \| null)` |  |
| message | no | `(string \| null)` |  |

## HyperAdoptionCandidate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| session_id | yes | `string` |  |
| session_title | yes | `string` |  |
| development_id | yes | `string` |  |
| goal | yes | `string` |  |
| run_id | yes | `string` |  |
| run_status | no | `"queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "paused" \| "succeeded"` | default: "succeeded" |
| source_version | yes | `string` |  |

## HyperAdoptionPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperAdoptionCandidate"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperTaskAdoption

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| resolution_id | yes | `string` | minLength: 1 |
| run_id | yes | `string` | minLength: 1 |
| source_version | yes | `string` | minLength: 1 |

## HyperTargetLookup

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| resolution_id | yes | `string` | minLength: 1 |
| reference | yes | `string` | minLength: 1 |

## HyperTargetPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperTargetResolution"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperTargetResolution

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source_input_revision | no | `(number \| null)` | Later original input that added this recipient to the existing plan. |
| id | yes | `string` |  |
| version | yes | `number` | minimum: 1 |
| objective_id | yes | `string` |  |
| source_input_id | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| proposal_index | yes | `number` | minimum: 0 |
| outcome | yes | `string` |  |
| workspace_reference | yes | `(string \| null)` |  |
| state | yes | `"needs_reference" \| "needs_choice" \| "registered"` |  |
| candidates | yes | `Array<Schemas["HyperWorkspaceSummary"]>` |  |
| workspace | yes | `(Schemas["HyperWorkspaceSummary"] \| null)` |  |
| basis | yes | `("id" \| "path" \| "alias" \| "user_choice" \| "native_task" \| "native_run" \| "existing_session" \| "binding" \| null)` |  |
| work_item_id | yes | `(string \| null)` |  |
| answer_text | yes | `(string \| null)` |  |
| existing_task_required | no | `boolean` | default: false |
| original_execution_ref | no | `(string \| null)` |  |
| instruction_received | no | `boolean` | default: false |
| adoption_run_id | no | `(string \| null)` |  |

## HyperPlanDependency

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| upstream_index | yes | `number` | minimum: 0 |
| downstream_index | yes | `number` | minimum: 0 |
| required_result | yes | `string` | minLength: 1 |

## HyperPrerequisite

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| upstream_outcome | yes | `string` |  |
| upstream_task_id | yes | `(string \| null)` |  |
| required_result | yes | `string` |  |
| state | yes | `"awaiting_workspace" \| "awaiting_delivery" \| "available" \| "read" \| "review_required"` |  |
| handoff | no | `(Schemas["HyperHandoffReference"] \| null)` |  |

## HyperPrerequisitePage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperPrerequisite"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperPendingSubject

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| version | yes | `number` | minimum: 1 |
| label | no | `(string \| null)` | default: null |

## HyperCheckSummary

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | yes | `string` |  |
| status | yes | `"passed" \| "failed" \| "blocked" \| "skipped" \| "missing" \| "stale"` |  |
| required | yes | `boolean` |  |

## HyperDeliveryReference

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| message_id | yes | `string` |  |
| message_version | yes | `number` | minimum: 1 |
| message_digest | yes | `string` |  |
| verification_status | yes | `"completed" \| "incomplete" \| "not_applicable"` |  |
| file_count | yes | `number` | minimum: 0 |
| user_ended | no | `(boolean \| null)` | default: null |

## HyperTaskExecution

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default: null |
| has_unknown_operations | no | `boolean` | default: false |
| generation | yes | `number` | minimum: 1 |
| run_status | yes | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |
| verification_strategy | no | `("standard" \| "goal" \| null)` | default: null |
| reason | no | `(string \| null)` | default: null |
| development_status | no | `("open" \| "active" \| "waiting" \| "paused" \| "completed" \| "cancelled" \| "recovery_required" \| null)` | default: null |
| checkpoint_id | no | `(string \| null)` | default: null |
| verification_snapshot_id | no | `(string \| null)` | default: null |
| checks | no | `Array<Schemas["HyperCheckSummary"]>` |  |
| delivery | no | `(Schemas["HyperDeliveryReference"] \| null)` | default: null |
| delivery_gap | no | `("missing_receipt" \| "unverified_answer" \| null)` | default: null |
| questions | no | `Array<Schemas["HyperPendingSubject"]>` |  |
| approvals | no | `Array<Schemas["HyperPendingSubject"]>` |  |

## HyperExecutionResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| session_id | yes | `string \| null` |  |
| status | yes | `"completed" \| "failed" \| "incomplete"` |  |
| verification_status | no | `"completed" \| "incomplete" \| "not_applicable" \| null` | Verification on the original workspace reply. Omitted for legacy summaries or absent receipts. |

## HyperNotification

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| objective_id | yes | `string` |  |
| objective_title | yes | `string` |  |
| purpose | yes | `"approval" \| "question" \| "workspace_choice" \| "blocked" \| "stage" \| "final" \| "workspace_report" \| "execution_summary" \| "milestone"` |  |
| subject_id | yes | `string` |  |
| state | yes | `"pending" \| "resolved" \| "recorded" \| "unavailable" \| "review_required"` |  |
| semantic_revision | yes | `number` | minimum: 1 |
| read_revision | yes | `number` | minimum: 0 |
| published_at | yes | `string` | format: "date-time" |
| source_count | yes | `number` | minimum: 0 |
| source | no | `(Schemas["HyperNotificationSource"] \| null)` |  |
| stage_previews | no | `Array<Schemas["HyperNotificationSource"]>` | Version-bound excerpts for the conversation when requested.; maxItems: 3 |
| execution_summary | no | `Array<Schemas["HyperExecutionResult"]>` | Recorded outcomes of ordinary work item execution. Formal acceptance is tracked separately. |

## HyperNotificationMember

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| state | yes | `"pending" \| "resolved" \| "recorded" \| "unavailable" \| "review_required"` |  |
| source | no | `(Schemas["HyperNotificationSource"] \| null)` |  |

## HyperNotificationPreferences

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| version | yes | `number` | minimum: 1 |
| progress_in_conversation | no | `boolean` | default: false |
| stage_badge | no | `boolean` | default: true |

## HyperNotificationPreferencesPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| progress_in_conversation | no | `boolean` |  |
| stage_badge | no | `boolean` |  |

## HyperProgressReportPreview

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | yes | `number` | minimum: 1 |
| digest | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| task_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |
| excerpt | yes | `string` | maxLength: 180 |
| created_at | yes | `string` | format: "date-time" |

## HyperLatestProgressReport

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| report | yes | `(Schemas["HyperProgressReportPreview"] \| null)` |  |

## HyperNotificationPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperNotification"]>` |  |
| unread_count | yes | `number` | minimum: 0 |
| event_position | no | `(Schemas["EventPosition"] \| null)` | Returned only when include_event_position is true. |
| reminder_count | no | `(number \| null)` | Returned when the client requests the preference-filtered reminder count. |
| next_cursor | no | `(string \| null)` |  |

## HyperNotificationRead

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| semantic_revision | yes | `number` | minimum: 1 |

## HyperNotificationReadReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| notification_id | yes | `string` |  |
| objective_id | yes | `string` |  |
| read_revision | yes | `number` | minimum: 1 |

## HyperNotificationSource

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"approval" \| "question" \| "message" \| "run" \| "target" \| "working_copy" \| "workspace_report"` |  |
| id | yes | `string` |  |
| version | yes | `number` | minimum: 1 |
| task_id | no | `(string \| null)` |  |
| workspace_id | no | `(string \| null)` |  |
| workspace_name | no | `(string \| null)` |  |
| session_id | no | `(string \| null)` |  |
| run_id | no | `(string \| null)` |  |
| generation | no | `(number \| null)` |  |
| label | no | `(string \| null)` |  |
| digest | no | `(string \| null)` |  |
| report_kind | no | `("result" \| "needs_decision" \| null)` |  |
| milestone | no | `("checking" \| "rechecking" \| "repairing" \| null)` |  |
| count | no | `(number \| null)` |  |

## HyperNotificationSources

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperNotificationMember"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperNotificationEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | no | `string` | Database generation of the notification change. Older events may omit it.; minLength: 1; maxLength: 256 |
| objective_id | yes | `string` | minLength: 1 |
| notification_id | yes | `string` | minLength: 1 |
| semantic_revision | yes | `number` | minimum: 1 |

## HyperNotificationEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"hyper.notification.published" \| "hyper.notification.changed"` |  |
| payload | yes | `Schemas["HyperNotificationEventPayload"]` |  |

## HyperTaskEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_id | no | `string` | Present when a published workspace result can change directory searches and recent work.; minLength: 1 |
| objective_id | yes | `string` | minLength: 1 |
| task_id | yes | `string` | minLength: 1 |
| source_version | yes | `number` | minimum: 1 |
| generation | yes | `number` | minimum: 1 |
| run_status | yes | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |

## HyperTaskEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"hyper.task.changed"` |  |
| payload | yes | `Schemas["HyperTaskEventPayload"]` |  |

## HyperTaskControlRequest

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| objective_id | no | `(string \| null)` |  |
| session_id | no | `(string \| null)` |  |
| run_id | no | `(string \| null)` |  |

## HyperTaskControlReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| task_id | yes | `string` |  |
| management_state | yes | `"managed" \| "detached" \| "source_retired"` |  |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| control_epoch | yes | `number` | minimum: 1 |
| version | yes | `number` | minimum: 1 |

## HyperTaskPriorityPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| objective_id | yes | `string` | minLength: 1 |
| priority | yes | `"normal" \| "urgent"` |  |

## HyperTaskPriorityReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| task_id | yes | `string` |  |
| priority | yes | `"normal" \| "urgent"` |  |
| version | yes | `number` | minimum: 1 |

## HyperTaskSettingsPatch

Additional properties: false. Conditional definitions: allOf, anyOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| control_epoch | yes | `number` | minimum: 1 |
| objective_control_epoch | yes | `number` | minimum: 1 |
| expected_run_id | no | `(string \| null)` |  |
| model_ref | no | `(string \| null)` |  |
| reasoning_effort | no | `(string \| null)` |  |
| permission_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` |  |
| apply_mode | no | `"next_turn" \| "stop_then_restart"` | default: "next_turn" |

## HyperTaskSettingsReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| task_id | yes | `string` |  |
| task_title | no | `(string \| null)` |  |
| objective_id | yes | `string` |  |
| settings_revision | yes | `number` | minimum: 1 |
| requested_settings | yes | `Schemas["HyperExecutionPreferences"]` |  |
| model_effect | yes | `"next_turn" \| "pending_restart" \| "unchanged"` |  |
| permission_effect | yes | `"next_tool" \| "next_run" \| "unchanged"` |  |
| run_id | no | `(string \| null)` |  |

## HyperInstructionReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| source_input_id | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| message_id | yes | `string` |  |
| message_version | yes | `number` | minimum: 1 |
| message_digest | yes | `string` |  |
| turn_id | yes | `string` |  |
| text | yes | `string` |  |
| status | no | `"delivered"` | default: "delivered" |
| delivered_at | yes | `string` | format: "date-time" |
| source_excerpt | no | `(string \| null)` | Verified portion of the follow-up actually forwarded to this work item. |
| reply | no | `(Schemas["HyperInstructionReply"] \| null)` |  |

## HyperInstructionReply

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |
| message_id | yes | `string` |  |
| message_version | yes | `number` | minimum: 1 |
| message_digest | yes | `string` |  |
| replied_at | yes | `string` | format: "date-time" |
| excerpt | yes | `string` | maxLength: 220 |
| summary | no | `(string \| null)` |  |

## HyperInstructionSource

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| objective_id | yes | `string` |  |
| input_id | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| database_epoch | yes | `string` |  |

## HyperInstructionPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperInstructionReceipt"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperTaskDetail

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| created_at | no | `(string \| null)` |  |
| browser_report | no | `(Schemas["BrowserReportReference"] \| null)` |  |
| priority | no | `"normal" \| "urgent"` | default: "normal" |
| dependency_revision | no | `(number \| null)` |  |
| id | yes | `string` |  |
| objective_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| outcome | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| state | yes | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused"` |  |
| ready_since | yes | `(string \| null)` |  |
| dependency_count | yes | `number` | minimum: 0 |
| version | yes | `number` | minimum: 1 |
| source_input_id | yes | `string` |  |
| requirement_id | yes | `string` |  |
| requested_settings | yes | `Schemas["HyperExecutionPreferences"]` |  |
| session_id | yes | `(string \| null)` |  |
| development_id | yes | `(string \| null)` |  |
| closure | yes | `string` |  |
| run_id | no | `(string \| null)` |  |
| dispatch_reason | no | `(string \| null)` |  |
| activity | yes | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused" \| "queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "verifying_checkpoint" \| "checking_startup" \| "preparing_workspace" \| "waiting_capacity" \| "resume_waiting_capacity" \| "approved_waiting_capacity" \| "resume_queued" \| "run_paused" \| "stopping" \| "execution_finished" \| "execution_failed" \| "session_unavailable"` |  |
| execution | no | `(Schemas["HyperTaskExecution"] \| null)` | default: null |
| intent | yes | `"active" \| "paused" \| "stopped"` |  |
| objective_intent | yes | `"active" \| "paused" \| "stopped"` |  |
| management_state | yes | `"managed" \| "detached" \| "source_retired"` |  |
| control_epoch | yes | `number` | minimum: 1 |
| run_permission | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| settings_revision | yes | `number` | minimum: 1 |
| objective_control_epoch | yes | `number` | minimum: 1 |
| current_model_ref | no | `(string \| null)` |  |
| current_reasoning_effort | no | `(string \| null)` |  |
| settings_source | no | `"original_instruction" \| "work_item"` | default: "original_instruction" |
| model_change_status | no | `("pending" \| "held" \| null)` |  |
| permission_ceiling | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |

## HyperTaskPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperTaskSummary"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperTaskSummary

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| created_at | no | `(string \| null)` |  |
| priority | no | `"normal" \| "urgent"` | default: "normal" |
| id | yes | `string` |  |
| objective_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| outcome | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| state | yes | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused"` |  |
| ready_since | yes | `(string \| null)` |  |
| dependency_count | yes | `number` | minimum: 0 |
| version | yes | `number` | minimum: 1 |
| activity | yes | `"registered" \| "ready" \| "dispatched" \| "dispatch_blocked" \| "waiting_dependency" \| "waiting_session" \| "awaiting_revalidation" \| "awaiting_plan" \| "optional_deferred" \| "paused" \| "stopped" \| "detached" \| "review_required" \| "workspace_unavailable" \| "workspace_dispatch_paused" \| "queued" \| "running" \| "waiting_input" \| "waiting_approval" \| "verifying_checkpoint" \| "checking_startup" \| "preparing_workspace" \| "waiting_capacity" \| "resume_waiting_capacity" \| "approved_waiting_capacity" \| "resume_queued" \| "run_paused" \| "stopping" \| "execution_finished" \| "execution_failed" \| "session_unavailable"` |  |

## HyperProfileEdit

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| workspace_version | yes | `number` | minimum: 1 |
| action | yes | `"add" \| "rename" \| "remove"` |  |
| alias | yes | `string` |  |
| previous_alias | no | `(string \| null)` |  |

## HyperWorkspaceActivityRef

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"report" \| "delivery"` |  |
| version | yes | `number` | minimum: 1 |
| digest | yes | `string` |  |
| task_id | yes | `string` |  |

## HyperWorkspaceActivity

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"report" \| "delivery"` |  |
| version | yes | `number` | minimum: 1 |
| digest | yes | `string` |  |
| task_id | yes | `string` |  |
| objective_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |
| occurred_at | yes | `string` | format: "date-time" |
| summary | yes | `string` |  |

## HyperWorkspaceActivityPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperWorkspaceActivity"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperPurposeEvidence

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| kind | yes | `"progress" \| "result" \| "needs_decision" \| "delivery"` |  |
| version | yes | `number` | minimum: 1 |
| digest | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| task_id | yes | `string` |  |
| session_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |
| objective_id | yes | `string` |  |
| reported_at | yes | `string` | format: "date-time" |
| summary | yes | `string` |  |

## HyperPurposeSuggestion

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| description | yes | `string` |  |
| source | yes | `Schemas["HyperPurposeEvidence"]` |  |

## HyperWorkspaceProfileReview

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| checked_state | no | `("unverified" \| "verified" \| "stale" \| "review_needed" \| "conflicting" \| null)` |  |
| workspace_id | yes | `string` |  |
| version | yes | `number` | minimum: 1 |
| database_epoch | yes | `string` |  |
| description | yes | `string` |  |
| state | yes | `"unverified" \| "verified" \| "stale" \| "review_needed" \| "conflicting"` |  |
| verified_source | no | `(Schemas["HyperPurposeEvidence"] \| null)` |  |
| checked_at | no | `(string \| null)` |  |
| suggestions | yes | `Array<Schemas["HyperPurposeSuggestion"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperPurposeDecision

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| decision | yes | `"accept" \| "ignore"` |  |
| source_id | yes | `string` | minLength: 1 |
| source_version | yes | `number` | minimum: 1 |
| source_digest | yes | `string` | minLength: 1 |

## HyperPurposeDecisionReceipt

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| suggestion_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| version | yes | `number` | minimum: 1 |
| decision | yes | `"accept" \| "ignore"` |  |
| source_id | yes | `string` |  |
| decided_at | yes | `string` | format: "date-time" |

## HyperWorkspaceSummary

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| recent_match | no | `(Schemas["HyperWorkspaceActivityRef"] \| null)` |  |
| description | no | `string` | default: "" |
| aliases | no | `Array<string>` |  |
| binding_revision | no | `(number \| null)` |  |
| location_epoch | no | `number` | default: 1; minimum: 1 |
| id | yes | `string` |  |
| version | yes | `number` | minimum: 1 |
| name | yes | `string` |  |
| root_path | yes | `string` |  |

## HyperWorkspacePolicy

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| intake | yes | `"inherit" \| "paused"` |  |
| workspace_id | yes | `string` |  |
| version | yes | `number` | minimum: 1 |

## HyperWorkspacePolicyPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| intake | yes | `"inherit" \| "paused"` |  |

## HyperWorkspacePage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperWorkspaceSummary"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## HyperAgentSummary

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| session_id | yes | `string` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |
| session_title | yes | `string` |  |
| updated_at | yes | `string` | format: "date-time" |
| run_id | yes | `(string \| null)` |  |
| run_status | yes | `("queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required" \| null)` |  |

## HyperAgentPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["HyperAgentSummary"]>` |  |
| next_cursor | no | `(string \| null)` |  |

## Id

Opaque identifier. Clients must not derive filesystem paths from it.

Type: `string`.

## Cursor

Opaque cursor bound to the event epoch or pagination snapshot and query.

Type: `string`.

## Digest

SHA-256 of canonical content.

Type: `string`.

## JsonValue

Application-defined finite JSON value. Unknown tool fields are allowed only inside explicitly dynamic values.

Type: `unknown`.

## JsonObject

Application-defined JSON object; not an escape from the enclosing request schema.

Type: `{ [key: string]: Schemas["JsonValue"] }`.

## JsonSchemaDocument

Restricted JSON Schema 2020-12. Only local $ref is permitted; the service validates the allowed vocabulary.

Type: `{ [key: string]: Schemas["JsonValue"] }`.

## Scope

Type: `"user" \| "workspace" \| "session"`.

## Permission

Type: `"workspace_readonly" \| "workspace_full" \| "full"`.

## ExecutionMode

Type: `"trusted_local" \| "isolated"`.

## ResourceSource

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| scope | yes | `"builtin" \| "user_common" \| "user_zeek" \| "workspace_common" \| "workspace_zeek" \| "plugin"` |  |
| scope_id | no | `(Schemas["Id"] \| null)` |  |
| path | no | `(string \| null)` |  |
| qualified_name | yes | `string` |  |
| writable | yes | `boolean` |  |
| digest | no | `(Schemas["Digest"] \| null)` |  |

## WriteScope

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| scope | yes | `"user" \| "workspace"` |  |
| workspace_id | no | `(Schemas["Id"] \| null)` |  |

## Diagnostic

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| code | yes | `string` |  |
| message | yes | `string` |  |
| path | no | `(string \| null)` |  |
| severity | yes | `"error" \| "warning" \| "info"` |  |
| details | no | `Schemas["JsonObject"]` |  |

## ErrorCode

Type: `"invalid_request" \| "invalid_workflow" \| "invalid_tool_group" \| "node_type_not_supported" \| "local_access_required" \| "permission_denied" \| "origin_rejected" \| "host_rejected" \| "resource_not_found" \| "session_busy" \| "approval_resolved" \| "run_generation_conflict" \| "merge_conflict" \| "idempotency_conflict" \| "event_cursor_expired" \| "snapshot_expired" \| "checkpoint_expired" \| "preview_expired" \| "version_conflict" \| "version_required" \| "capacity_exceeded" \| "dependency_unavailable" \| "system_keyring_unavailable" \| "env_missing" \| "model_capability_unsupported" \| "credential_unavailable" \| "unsupported_media_type" \| "payload_too_large" \| "range_not_satisfiable" \| "operation_result_unknown" \| "dependency_conflict" \| "internal_error"`.

## ErrorResponse

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| error | yes | `{ "code": Schemas["ErrorCode"]; "message": string; "retryable": boolean; "request_id": Schemas["Id"]; "details"?: Schemas["JsonObject"]; [key: string]: unknown }` |  |

## JobAccepted

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| job_id | yes | `Schemas["Id"]` |  |
| status | yes | `"queued" \| "running" \| "waiting_approval"` |  |
| operation_id | no | `(Schemas["Id"] \| null)` |  |
| links | yes | `{ [key: string]: string }` |  |

## RunAccepted

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness_selection_applied | no | `boolean` | default: false |
| turn_id | yes | `Schemas["Id"]` |  |
| run_id | yes | `Schemas["Id"]` |  |
| status | yes | `Schemas["RunStatus"]` |  |
| generation | yes | `number` | minimum: 1 |
| version | yes | `number` | minimum: 1 |
| links | yes | `{ [key: string]: string }` |  |

## ArtifactRef

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| artifact_id | yes | `Schemas["Id"]` |  |
| digest | no | `(Schemas["Digest"] \| null)` |  |
| media_type | no | `string` |  |
| byte_length | no | `number` | minimum: 0 |

## ValidationResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| valid | yes | `boolean` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |
| compiled_graph_digest | no | `(Schemas["Digest"] \| null)` |  |
| capabilities | no | `Schemas["JsonObject"]` |  |

## CheckpointRef

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| thread_id | yes | `Schemas["Id"]` |  |
| checkpoint_ns | yes | `string` |  |
| checkpoint_id | yes | `Schemas["Id"]` |  |
| graph_version | yes | `string` |  |
| config_digest | yes | `Schemas["Digest"]` |  |

## InputTextBlock

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| type | yes | `"text"` |  |
| text | yes | `string` | minLength: 1 |

## InputImageBlock

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| type | yes | `"image"` |  |
| artifact_id | yes | `Schemas["Id"]` |  |
| detail | no | `"auto" \| "low" \| "high"` | default: "auto" |

## InputBlock

Type: `(Schemas["InputTextBlock"] \| Schemas["InputImageBlock"])`.

## UserInput

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| content_blocks | yes | `Array<Schemas["InputBlock"]>` | minItems: 1 |
| attachments | no | `Array<Schemas["Id"]>` | default: []; uniqueItems: true |
| mentioned_agents | no | `Array<string>` | Forced specialist references for turns and steering inputs. Answers cannot request new specialists.; default: []; uniqueItems: true |
| selected_skill_ids | no | `Array<string>` | Explicit skill resource IDs to load before the main Agent processes this input.; uniqueItems: true |

## ContentBlock

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| type | yes | `"text" \| "image" \| "reasoning" \| "tool_call" \| "tool_result" \| "artifact"` |  |
| block_id | no | `Schemas["Id"]` |  |
| text | no | `(string \| null)` |  |
| artifact_id | no | `(Schemas["Id"] \| null)` |  |
| tool_call_id | no | `(Schemas["Id"] \| null)` |  |
| tool_name | no | `(string \| null)` |  |
| data | no | `Schemas["JsonValue"]` |  |

## FormatSelection

Type: `"html" \| "markdown" \| "json"`.

## ExportOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| format | yes | `Schemas["FormatSelection"]` |  |
| include_subagent_details | no | `boolean` | default: false |
| include_artifacts | no | `boolean` | default: false |
| include_images | no | `boolean` | default: false |

## SourceReference

Type: `({ "kind": "local"; "path": string } \| { "kind": "git"; "url": string; "ref"?: (string \| null) } \| { "kind": "artifact"; "artifact_id": Schemas["Id"] })`.

## ExecutionContext

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| mode | yes | `Schemas["ExecutionMode"]` |  |
| environment_id | no | `(Schemas["Id"] \| null)` |  |
| working_copy_id | no | `(Schemas["Id"] \| null)` |  |
| trusted_host_mcp | no | `boolean` | default: false |

## Usage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| cache_read_tokens | no | `(number \| null)` | Reported cache reads within input_tokens. Omitted when unavailable. |
| cache_creation_tokens | no | `(number \| null)` | Reported cache writes within input_tokens. Omitted when unavailable. |
| reasoning_tokens | no | `(number \| null)` | Reported reasoning within output_tokens. Omitted when unavailable. |
| input_tokens | no | `(number \| null)` |  |
| output_tokens | no | `(number \| null)` |  |
| total_tokens | no | `(number \| null)` |  |
| cost_amount | no | `(number \| null)` |  |
| currency | no | `(string \| null)` |  |
| estimated | yes | `boolean` |  |
| source | yes | `"provider" \| "local_estimate" \| "unavailable"` |  |

## RunStatus

Type: `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"`.

## JobStatus

Type: `"queued" \| "running" \| "cancelling" \| "waiting_approval" \| "succeeded" \| "failed" \| "cancelled" \| "recovery_required"`.

## Limits

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| concurrent_runs | no | `number` | Concurrent run workers per service process. Additional runs remain in the durable queue.; default: 5; minimum: 1 |
| subagents_per_run | no | `number` | default: 5; minimum: 1 |
| concurrent_model_requests | no | `number` | default: 10; minimum: 1 |
| tool_timeout_seconds | no | `number` | default: 120; minimum: 1 |
| event_retention_days | no | `number` | default: 7; minimum: 1 |
| checkpoints_per_thread | no | `number` | default: 100; minimum: 1 |
| database_backups | no | `number` | default: 5; minimum: 1 |

## SearchSettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| provider | no | `"tavily" \| "brave"` | default: "tavily" |
| credential_ref | no | `(Schemas["Id"] \| null)` |  |
| enabled | no | `boolean` | default: true |

## MemorySettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| automatic_extraction | no | `boolean` | default: false |
| extraction_model_ref | no | `(string \| null)` |  |
| top_k | no | `number` | default: 5; minimum: 1 |
| retrieval_enabled | no | `boolean` | default: true |
| embedding_provider_ref | no | `(string \| null)` | Service-level reference to an enabled user provider with an embedding profile.; default: null |

## ToolPermissionSettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| automatic_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "workspace_full" |
| max_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "full" |
| allowed_tools | no | `(Array<string> \| null)` | default: null; uniqueItems: true |

## ServiceSettings

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness_mode | no | `"standard" \| "sim"` | default: "standard" |
| available_harness_modes | no | `Array<"standard" \| "sim">` |  |
| pipeline | no | `Schemas["PipelineSettings"]` |  |
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| limits | yes | `Schemas["Limits"]` |  |
| search | yes | `Schemas["SearchSettings"]` |  |
| memory | yes | `Schemas["MemorySettings"]` |  |
| default_model_ref | no | `(string \| null)` | Service default used after turn, session, agent, and workspace model preferences.; default: null |
| allowed_origins | yes | `Array<string>` |  |
| diagnostics | no | `Array<Schemas["Diagnostic"]>` |  |
| exports | no | `Schemas["ExportSettings"]` |  |
| working_copies | no | `Schemas["WorkingCopySettings"]` |  |
| forks | no | `Schemas["ForkSettings"]` | Service-level fork limits. Only user configuration may set these limits. |
| context | no | `Schemas["ContextSettings"]` |  |
| installations | no | `Schemas["InstallationSettings"]` |  |

## SettingsPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness_mode | no | `"standard" \| "sim"` |  |
| pipeline | no | `Schemas["PipelineSettings"]` |  |
| limits | no | `Schemas["Limits"]` |  |
| search | no | `Schemas["SearchSettings"]` |  |
| memory | no | `Schemas["MemorySettings"]` |  |
| default_model_ref | no | `(string \| null)` | Omit to keep the current default; null clears it for subsequent turns. |
| allowed_origins | no | `Array<string>` |  |
| exports | no | `Schemas["ExportSettings"]` |  |
| working_copies | no | `Schemas["WorkingCopySettings"]` |  |
| forks | no | `Schemas["ForkSettings"]` | Service-level fork limits. Only user configuration may set these limits. |
| context | no | `Schemas["ContextSettings"]` |  |
| installations | no | `Schemas["InstallationSettings"]` |  |

## Health

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| status | yes | `"ok" \| "degraded" \| "unavailable"` |  |
| service_version | yes | `string` |  |
| storage | yes | `"ready" \| "unavailable"` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## Capabilities

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| api_version | yes | `"v1"` |  |
| openapi_version | no | `"3.1.0"` |  |
| workflow_node_types | yes | `Array<"agent" \| "branch" \| "approval" \| "mcp_tool" \| "subgraph">` |  |
| execution_backends | yes | `Array<Schemas["ExecutionMode"]>` |  |
| pty | yes | `false` |  |
| client_authentication | yes | `"none"` |  |
| limits | yes | `Schemas["Limits"]` |  |
| diagnostics | no | `Array<Schemas["Diagnostic"]>` |  |
| implemented_operations | no | `Array<string>` | Operation identifiers implemented by this service build; backend availability remains separate. |

## WorkspaceAvailability

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_id | yes | `string` | minLength: 1 |
| workspace_version | yes | `number` | minimum: 1 |
| root_path | yes | `string` |  |
| status | yes | `"available" \| "missing" \| "inaccessible" \| "changed" \| "unknown"` |  |
| checked_at | yes | `string` | format: "date-time" |

## WorkspaceReassociate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| root_path | yes | `string` | minLength: 1 |

## Workspace

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| description | no | `string` | default: ""; maxLength: 2048 |
| aliases | no | `Array<string>` | maxItems: 32 |
| modified_at | no | `(string \| null)` |  |
| id | yes | `string` | minLength: 1 |
| version | no | `number` | default: 1; minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| archived | no | `boolean` | default: false |
| deleted_at | no | `(string \| null)` | default: null |
| root_path | yes | `string` |  |
| name | yes | `string` |  |
| vcs_kind | yes | `"git" \| "none"` |  |
| configuration_version | no | `number` | default: 1; minimum: 1 |
| execution_backends | no | `Array<"trusted_local" \| "isolated">` |  |
| diagnostics | no | `Array<Schemas["Diagnostic"]>` |  |

## WorkspaceCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| description | no | `string` | default: ""; maxLength: 2048 |
| aliases | no | `Array<string>` | maxItems: 32 |
| root_path | yes | `string` | minLength: 1 |
| name | no | `string` | minLength: 1 |

## WorkspacePatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| description | no | `string` | maxLength: 2048 |
| aliases | no | `Array<string>` | maxItems: 32 |
| name | no | `string` | minLength: 1 |
| archived | no | `boolean` |  |

## EffectiveConfiguration

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| version | yes | `number` | minimum: 1 |
| config_digest | yes | `string` |  |
| effective | yes | `{ [key: string]: Schemas["JsonValue"] }` |  |
| source_layers | yes | `Array<Schemas["ResourceSource"]>` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |
| inherited | no | `{ [key: string]: Schemas["JsonValue"] }` |  |
| overrides | no | `{ [key: string]: Schemas["JsonValue"] }` |  |

## WorkspaceConfigurationPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness_mode | no | `"standard" \| "sim"` |  |
| model_ref | no | `(string \| null)` | default: null |
| execution_mode | no | `"trusted_local" \| "isolated"` |  |
| memory | no | `Schemas["MemorySettings"]` |  |
| search | no | `Schemas["SearchSettings"]` |  |
| context | no | `Schemas["ContextSettings"]` |  |
| reset_fields | no | `Array<string>` | Remove workspace overrides to inherit user settings; use paths such as memory.top_k.; maxItems: 32 |

## WorkspaceImport

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source_ref | yes | `Schemas["SourceReference"]` |  |
| selection | yes | `Array<"configuration" \| "sessions" \| "memories" \| "workflows" \| "skills" \| "agents">` | minItems: 1; uniqueItems: true |
| conflict_policy | no | `"reject" \| "rename"` | default: "reject" |

## WorkspaceExport

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| selection | yes | `Array<"configuration" \| "sessions" \| "memories" \| "workflows" \| "skills" \| "agents">` | minItems: 1; uniqueItems: true |

## Session

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| reasoning_effort | no | `string \| null` | Session override for the selected main model; null inherits its configured default. Applies to newly accepted runs.; default: null; pattern: "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "workspace_full" |
| id | yes | `string` | minLength: 1 |
| version | no | `number` | default: 1; minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| deleted_at | no | `(string \| null)` | default: null |
| purged_at | no | `(string \| null)` | default: null |
| deletion_job_id | no | `(string \| null)` | default: null |
| workspace_id | yes | `(string \| null)` |  |
| title | yes | `string` |  |
| model_ref | no | `(string \| null)` | default: null |
| execution_mode | yes | `"trusted_local" \| "isolated"` |  |
| parent_session_id | no | `(string \| null)` | default: null |
| working_copy_id | no | `(string \| null)` | default: null |
| active_run_id | no | `(string \| null)` | default: null |
| archived | no | `boolean` | default: false |
| context_epoch | no | `number` | default: 0; minimum: 0 |

## SessionActivityItem

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `string` |  |
| id | yes | `string` |  |
| status | yes | `string` |  |

## SessionActivity

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| session_id | yes | `string` |  |
| can_delete | yes | `boolean` |  |
| resources | yes | `Array<Schemas["SessionActivityItem"]>` |  |

## SessionStop

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_version | yes | `number` | minimum: 1 |

## SessionFromMessage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default: null |
| verification_strategy | no | `("standard" \| "goal" \| null)` | Atomically select the first task's verification strategy without changing permissions.; default: null |
| reasoning_effort | no | `string \| null` | Session override for the selected main model; null inherits its configured default.; default: null; pattern: "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "workspace_full" |
| workspace_id | yes | `(string \| null)` |  |
| execution_mode | yes | `"trusted_local" \| "isolated"` |  |
| input | yes | `Schemas["UserInput"]` |  |
| model_ref | no | `(string \| null)` | default: null |

## SessionStarted

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| session | yes | `Schemas["Session"]` |  |
| run | yes | `Schemas["RunAccepted"]` |  |
| title_job_id | no | `(string \| null)` | default: null |

## SessionPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_id | no | `string` | Attach a workspace to an idle projectless session. Existing workspace bindings and frozen run configurations cannot be changed; null is not allowed.; minLength: 1 |
| reasoning_effort | no | `string \| null` | Omit to preserve the session preference; null restores the selected model default. Applies to newly accepted runs.; pattern: "^[a-z][a-z0-9_-]{0,31}$" |
| permission_level | no | `"workspace_readonly" \| "workspace_full" \| "full"` | Applies immediately to subsequent tool dispatches in this session, including active delegates. Does not change other sessions. |
| title | no | `string` |  |
| model_ref | no | `(string \| null)` |  |
| archived | no | `boolean` |  |

## SessionTree

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| root_session_id | yes | `string` | minLength: 1 |
| sessions | yes | `Array<Schemas["Session"]>` |  |
| snapshot_cursor | yes | `string` | minLength: 1 |

## Message

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | no | `(Schemas["Id"] \| null)` |  |
| invocation_id | no | `(Schemas["Id"] \| null)` |  |
| attempt_id | no | `(Schemas["Id"] \| null)` |  |
| role | yes | `"user" \| "assistant" \| "tool" \| "system" \| "coordinator"` |  |
| agent_name | no | `(string \| null)` |  |
| content_blocks | yes | `Array<Schemas["ContentBlock"]>` |  |
| status | yes | `"streaming" \| "completed" \| "failed" \| "superseded"` |  |
| source_ids | no | `Array<Schemas["Id"]>` |  |
| content_digest | yes | `Schemas["Digest"]` |  |

## MessageHit

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| message | yes | `Schemas["Message"]` |  |
| snippet | yes | `string` |  |
| score | no | `(number \| null)` |  |

## Turn

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| session_id | yes | `Schemas["Id"]` |  |
| ordinal | yes | `number` | minimum: 1 |
| status | yes | `"queued" \| "active" \| "completed" \| "failed" \| "cancelled"` |  |
| input | yes | `Schemas["UserInput"]` |  |
| effective_run_id | yes | `(Schemas["Id"] \| null)` |  |

## TurnCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default: null |
| verification_policy_target | no | `(Schemas["VerificationPolicyTarget"] \| null)` | default: null |
| verification_strategy | no | `("standard" \| "goal" \| null)` | Initial policy for a newly admitted task. Existing tasks use versioned Goal controls.; default: null |
| input | yes | `Schemas["UserInput"]` |  |
| model_ref | no | `(string \| null)` |  |
| busy_action | no | `"reject" \| "queue"` | default: "queue" |
| development_action | no | `"auto" \| "new" \| "continue"` | default: "auto" |
| development_id | no | `(string \| null)` | default: null |

## TurnRetry

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| retry_of_run_id | yes | `Schemas["Id"]` |  |
| model_ref | no | `(string \| null)` |  |

## Run

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness_mode | no | `("standard" \| "sim" \| null)` | default: null |
| harness_mode_source | no | `("draft" \| "workspace" \| "user" \| "default" \| null)` | default: null |
| pending_hyper_adoption | no | `(string \| null)` | Selected work item awaiting a native execution boundary. Selection grants no execution authority. |
| execution_limit_ref | no | `(string \| null)` |  |
| execution_limit | no | `(Schemas["RunExecutionLimit"] \| null)` |  |
| awaiting_children | no | `boolean` | The coordinator waits for background child progress; this run remains active.; default: false |
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| turn_id | yes | `Schemas["Id"]` |  |
| session_id | yes | `Schemas["Id"]` |  |
| status | yes | `Schemas["RunStatus"]` |  |
| reason | no | `string` | Safe public reason for the latest run status; retained across snapshot reloads. |
| generation | yes | `number` | minimum: 1 |
| thread_id | yes | `Schemas["Id"]` |  |
| workflow_version_id | no | `(Schemas["Id"] \| null)` |  |
| config_digest | yes | `Schemas["Digest"]` |  |
| graph_version | yes | `string` |  |
| elapsed_ms | yes | `number` | minimum: 0 |
| prior_elapsed_ms | no | `number` | Active runtime accumulated by earlier safe-handoff segments; add elapsed_ms for display only.; default: 0; minimum: 0 |
| checkpoint_ref | no | `(Schemas["CheckpointRef"] \| null)` |  |
| checkpoint_sync | yes | `"unverified" \| "confirmed" \| "mismatch"` |  |
| pending_input_ids | yes | `Array<Schemas["Id"]>` |  |
| pending_approval_ids | yes | `Array<Schemas["Id"]>` |  |
| usage | yes | `Schemas["Usage"]` |  |
| origin_run_id | no | `(Schemas["Id"] \| null)` |  |
| retry_of_run_id | no | `(Schemas["Id"] \| null)` |  |
| phases | yes | `Array<Schemas["PhaseSummary"]>` |  |
| development_id | no | `(string \| null)` | default: null |

## RunExecutionLimit

Host-issued permission ceiling bound to a Run and its source mandate.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| development_history_only | no | `boolean` | Restrict automatic conversation history to this independent development.; default: false |
| source_passages_verified | no | `boolean` | default: false |
| allowed_model_routes | no | `({ [key: string]: string } \| null)` |  |
| id | yes | `Schemas["Id"]` |  |
| work_item_id | yes | `Schemas["Id"]` |  |
| mandate_id | yes | `Schemas["Id"]` |  |
| mandate_revision | yes | `number` | minimum: 1 |
| permission_level | yes | `"workspace_readonly" \| "workspace_full" \| "full"` |  |
| authorized_permission | no | `("workspace_readonly" \| "workspace_full" \| "full" \| null)` |  |
| permission_epoch | no | `number` | default: 0; minimum: 0 |

## Invocation

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | minLength: 1 |
| version | no | `number` | default: 1; minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| run_id | yes | `string` | minLength: 1 |
| parent_id | no | `(string \| null)` | default: null |
| kind | yes | `"main_agent" \| "subagent" \| "command_check" \| "workflow"` |  |
| agent_ref | no | `(string \| null)` | default: null |
| task_id | no | `(string \| null)` | default: null |
| title | no | `(string \| null)` | default: null |
| depth | no | `number` | default: 0; minimum: 0 |
| generation | yes | `number` | minimum: 1 |
| status | no | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` | default: "running" |
| model_ref | no | `(string \| null)` | default: null |
| summary | no | `(string \| null)` | default: null |
| structured_result | no | `({ [key: string]: Schemas["JsonValue"] } \| null)` | default: null |
| artifact_ids | no | `Array<string>` |  |
| usage | no | `Schemas["Usage"]` |  |
| debug_capabilities | no | `Array<"events" \| "context" \| "state" \| "node_breakpoints">` |  |
| input_snapshot_id | no | `(string \| null)` | default: null |
| output_snapshot_id | no | `(string \| null)` | default: null |
| output_integrated | no | `boolean` | default: false |
| phases | no | `Array<Schemas["PhaseSummary"]>` |  |

## Attempt

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| output_performance | no | `(Schemas["ModelOutputPerformance"] \| null)` | Final local model timing and output measurement; null when not observed. |
| model_ref | no | `(string \| null)` | Configured model used by this attempt; null for non-model attempts or unavailable model metadata. |
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| run_id | yes | `Schemas["Id"]` |  |
| invocation_id | no | `(Schemas["Id"] \| null)` |  |
| parent_attempt_id | no | `(Schemas["Id"] \| null)` |  |
| kind | yes | `"graph" \| "model" \| "tool"` |  |
| attempt_number | yes | `number` | minimum: 1 |
| status | yes | `"running" \| "succeeded" \| "failed" \| "cancelled"` |  |
| error | no | `(Schemas["Diagnostic"] \| null)` |  |

## ModelOutputPerformance

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| duration_ms | yes | `number` | minimum: 0 |
| first_output_ms | no | `(number \| null)` | default: null |
| first_text_ms | no | `(number \| null)` | default: null |
| output_tokens | no | `(number \| null)` | default: null |
| observed_output_tokens | no | `number` | default: 0; minimum: 0 |
| source | yes | `"provider" \| "local_estimate" \| "unavailable"` |  |

## OutputRate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| invocation_id | no | `(string \| null)` | default: null |
| mode | yes | `"realtime" \| "average"` |  |
| tokens_per_second | no | `(number \| null)` | default: null |
| estimated | yes | `boolean` |  |
| incomplete | no | `boolean` | default: false |
| output_tokens | no | `(number \| null)` | default: null |
| model_duration_ms | no | `number` | default: 0; minimum: 0 |
| model_calls | no | `number` | default: 0; minimum: 0 |
| window_ms | no | `number` | default: 3000 |
| refresh_ms | no | `number` | default: 1000 |
| sampled_at | yes | `string` | format: "date-time" |
| model_activity | no | `(Schemas["ModelActivity"] \| null)` | Live model activity. Scheduled retries are separately retained in message history.; default: null |

## UsageSubtotal

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| known_sum | yes | `number` | minimum: 0 |
| reported_requests | yes | `number` | minimum: 1 |

## UsageBreakdown

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| requests | yes | `number` | minimum: 0 |
| input_tokens | yes | `(number \| null)` |  |
| output_tokens | yes | `(number \| null)` |  |
| total_tokens | yes | `(number \| null)` |  |
| cache_read_tokens | yes | `(number \| null)` |  |
| cache_creation_tokens | yes | `(number \| null)` |  |
| reasoning_tokens | yes | `(number \| null)` |  |
| partial_usage | no | `{ [key: string]: Schemas["UsageSubtotal"] }` |  |

## RunMetrics

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| harness_mode | yes | `("standard" \| "sim" \| null)` |  |
| harness_mode_source | yes | `("draft" \| "workspace" \| "user" \| "default" \| null)` |  |
| requests | yes | `number` | minimum: 0 |
| usage | yes | `Schemas["Usage"]` |  |
| partial_usage | no | `{ [key: string]: Schemas["UsageSubtotal"] }` |  |
| actor | yes | `{ [key: string]: Schemas["UsageBreakdown"] }` |  |
| activity | yes | `{ [key: string]: Schemas["UsageBreakdown"] }` |  |
| input_estimates | yes | `{ [key: string]: (number \| null) }` |  |
| latest_input | yes | `{ [key: string]: (number \| null) }` |  |
| working_context | yes | `{ [key: string]: (number \| string) }` |  |

## ModelActivity

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| state | yes | `"waiting" \| "receiving" \| "retrying"` |  |
| invocation_id | yes | `string` |  |
| attempt_id | no | `(string \| null)` | default: null |
| retry_attempt | no | `number` | default: 0; minimum: 0 |
| max_retries | no | `number` | default: 0; minimum: 0 |
| reason | no | `("timeout" \| "connection" \| "service_unavailable" \| "rate_limited" \| "transient_error" \| null)` | default: null |

## RunInput

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| run_id | yes | `Schemas["Id"]` |  |
| kind | yes | `"steer" \| "answer"` |  |
| status | yes | `"pending" \| "applied" \| "rejected" \| "superseded"` |  |
| expected_generation | yes | `number` | minimum: 1 |
| applied_generation | yes | `(number \| null)` |  |
| input | yes | `Schemas["UserInput"]` |  |
| question_id | no | `(Schemas["Id"] \| null)` |  |

## RunInputCreate

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"steer" \| "answer"` |  |
| input | yes | `Schemas["UserInput"]` |  |
| expected_generation | yes | `number` | minimum: 1 |
| question_id | no | `Schemas["Id"]` |  |

## RunCancel

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_version | yes | `number` | minimum: 1 |
| expected_generation | yes | `number` | minimum: 1 |
| reason | no | `string` |  |

## ResumePreviewCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| checkpoint_ref | yes | `Schemas["CheckpointRef"]` |  |
| expected_generation | yes | `number` | minimum: 1 |

## ResumePreview

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | minLength: 1 |
| version | no | `number` | default: 1; minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| preview_id | yes | `string` |  |
| side_effects | yes | `Array<Schemas["Operation"]>` |  |
| file_differences | yes | `Array<Schemas["ChangeFile"]>` |  |
| source_run_id | yes | `string` |  |
| source_version | yes | `number` | minimum: 1 |
| session_id | yes | `string` |  |
| checkpoint_ref | yes | `Schemas["CheckpointRef"]` |  |
| checkpoint_generation | yes | `number` | minimum: 1 |
| impact_digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| expires_at | yes | `string` | format: "date-time" |
| filesystem_action | no | `"keep_current_copy"` | default: "keep_current_copy" |
| working_copy_id | no | `(string \| null)` | default: null |
| current_snapshot_id | no | `(string \| null)` | default: null |
| comparison_snapshot_id | no | `(string \| null)` | default: null |
| comparison_kind | yes | `"run_baseline" \| "copy_baseline" \| "no_workspace"` |  |
| changed_paths | no | `Array<string>` |  |
| prior_operation_ids | no | `Array<string>` |  |
| warnings | no | `Array<string>` |  |

## RunResume

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_version | yes | `number` | minimum: 1 |
| expected_generation | yes | `number` | minimum: 1 |
| action | yes | `"continue" \| "replay"` |  |
| checkpoint_ref | yes | `Schemas["CheckpointRef"]` |  |
| resume_values | no | `Schemas["JsonObject"]` |  |
| preview_id | no | `Schemas["Id"]` |  |
| impact_digest | no | `Schemas["Digest"]` |  |

## Checkpoint

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| checkpoint_ref | yes | `Schemas["CheckpointRef"]` |  |
| recoverable | yes | `boolean` |  |
| reason | no | `(string \| null)` |  |
| superstep | yes | `number` | minimum: 0 |
| protected_by | yes | `Array<Schemas["Id"]>` | Retaining resource IDs or reserved retention:<reason> markers. |
| source_run_id | yes | `Schemas["Id"]` |  |
| generation | yes | `number` | minimum: 1 |
| saved_at | no | `(string \| null)` | Time at which this checkpoint was written. |
| turn_number | no | `(number \| null)` |  |
| task_excerpt | no | `(string \| null)` | Bounded excerpt of the originating user turn in this session. |
| position | no | `("context" \| "intent" \| "implementation" \| "coordination" \| "verification" \| "repair" \| "prepare_response" \| "response" \| "conclusion" \| "complete" \| "workflow" \| null)` | Recorded position of the saved execution. |
| evidence_round | no | `(number \| null)` |  |
| outcome_counts | no | `{ [key: string]: number }` | Item verdicts recorded in required reviews at this checkpoint. |
| changed_paths | no | `Array<string>` | Up to four workspace-relative paths recorded by verification.; maxItems: 4 |
| changed_path_count | no | `number` | minimum: 0 |
| recorded_nodes | no | `Array<string>` | Up to four node names with a recorded workflow result, excluding their inputs and outputs.; maxItems: 4 |
| recorded_node_count | no | `number` | Number of distinct workflow nodes with a result at this checkpoint.; minimum: 0 |

## ForkPreviewCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| message_id | yes | `string` | minLength: 1 |
| expected_message_version | yes | `number` | minimum: 1 |

## ForkPreview

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | minLength: 1 |
| version | yes | `number` | default: 1; minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| preview_id | yes | `string` | minLength: 1 |
| history_prefix_hash | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| requested_message_id | yes | `string` | minLength: 1 |
| projection_boundary | yes | `(string \| null)` |  |
| omitted_open_group_ids | yes | `Array<string>` |  |
| omitted_message_ids | no | `Array<string>` |  |
| file_snapshot_ref | yes | `(string \| null)` |  |
| available_snapshot_ids | yes | `Array<string>` |  |
| available_snapshots | no | `Array<Schemas["FileBoundary"]>` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |
| expires_at | yes | `string` | format: "date-time" |

## ForkCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| preview_id | yes | `string` | minLength: 1 |
| history_prefix_hash | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| title | no | `string` | default: "" |

## Job

Additional properties: true. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| kind | yes | `"workspace_import" \| "workspace_registration" \| "workspace_export" \| "fork" \| "export" \| "share" \| "installation" \| "git" \| "memory_extraction" \| "mcp_connection" \| "index_rebuild" \| "provider_test" \| "model_discovery" \| "workflow_conversion" \| "working_copy" \| "changeset" \| "approval_continuation" \| "hyper_coordination" \| "hyper_conversation" \| "hyper_review" \| "hyper_experience" \| "session_title" \| "session_delete"` |  |
| status | yes | `Schemas["JobStatus"]` |  |
| run_id | no | `(Schemas["Id"] \| null)` |  |
| attempts | yes | `number` | minimum: 0 |
| result | yes | `(Schemas["JobResult"] \| null)` |  |
| artifact_ids | yes | `Array<Schemas["Id"]>` |  |
| approval_ids | yes | `Array<Schemas["Id"]>` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## Artifact

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| digest | yes | `Schemas["Digest"]` |  |
| media_type | yes | `string` |  |
| byte_length | yes | `number` | minimum: 0 |
| filename | no | `(string \| null)` |  |
| status | yes | `"preparing" \| "ready" \| "unavailable"` |  |
| content_url | yes | `string` | format: "uri-reference" |
| origin | yes | `Schemas["JsonObject"]` | External file artifacts identify operation_id, run_id and file_stage=before/after. Canonical artifacts published from uploaded evidence also identify reconciled_from. Snapshot artifacts identify snapshot_id and run_id. New records also include snapshot_role as manifest or file; this optional metadata does not alter immutable content digests. |

## ArtifactUpload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| file | yes | `string` | format: "binary" |
| purpose | no | `"message" \| "import" \| "evidence"` | default: "message" |
| session_id | no | `Schemas["Id"]` |  |
| filename | no | `string` |  |

## SharePreview

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| preview_id | yes | `Schemas["Id"]` |  |
| visibility | yes | `"public" \| "secret"` | default: "public" |
| content_digest | yes | `Schemas["Digest"]` |  |
| files | yes | `Array<{ "name": string; "content": string; [key: string]: unknown }>` |  |
| excluded_artifact_ids | yes | `Array<Schemas["Id"]>` |  |
| expires_at | yes | `string` | format: "date-time" |
| description | no | `string` | default: "" |

## SharePreviewCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| visibility | no | `"public" \| "secret"` | default: "public" |
| description | no | `string` |  |
| options | yes | `Schemas["ExportOptions"]` |  |

## ShareCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| preview_id | yes | `Schemas["Id"]` |  |
| content_digest | yes | `Schemas["Digest"]` |  |
| visibility | no | `"public" \| "secret"` | default: "public" |
| credential_ref | yes | `Schemas["Id"]` |  |

## RunSnapshot

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| snapshot_version | yes | `number` | minimum: 1 |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |
| run | yes | `Schemas["Run"]` |  |
| messages | yes | `Array<Schemas["Message"]>` |  |
| approvals | yes | `Array<Schemas["Approval"]>` |  |
| invocations | yes | `Array<Schemas["Invocation"]>` |  |
| checkpoint_sync | yes | `"unverified" \| "confirmed" \| "mismatch"` |  |
| page_links | yes | `{ [key: string]: string }` |  |
| questions | yes | `Array<Schemas["RunQuestion"]>` |  |
| inputs | yes | `Array<Schemas["RunInput"]>` |  |

## WorkspacePage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Workspace"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## SessionPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Session"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## MessagePage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Message"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## MessageHitPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["MessageHit"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## TurnPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Turn"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## RunPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Run"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## AttemptPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Attempt"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## InvocationPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Invocation"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## CheckpointPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Checkpoint"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## CheckpointDetails

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| session_id | yes | `string` |  |
| source_run_id | yes | `string` |  |
| checkpoint_id | yes | `string` |  |
| section | yes | `"paths" \| "passed" \| "blocked" \| "failed"` |  |
| total | yes | `number` | minimum: 0 |
| next_offset | yes | `(number \| null)` |  |
| paths | yes | `Array<string>` |  |
| items | yes | `Array<Schemas["CheckpointCriterion"]>` |  |

## CheckpointCriterion

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| check | yes | `string` |  |
| requirement | yes | `(string \| null)` |  |
| evidence | yes | `(string \| null)` |  |

## ArtifactPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Artifact"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## JobPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Job"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## PhaseSummary

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| intent | no | `(Schemas["IntentDecision"] \| null)` | default: null |
| details | no | `{ [key: string]: unknown }` | default: {} |
| phase | yes | `"context" \| "intent" \| "execute" \| "verify" \| "fix" \| "response"` |  |
| iteration | yes | `number` | minimum: 0 |
| status | yes | `"started" \| "completed" \| "skipped" \| "failed"` |  |
| reason | no | `(string \| null)` |  |
| usage | yes | `Schemas["Usage"]` |  |
| generation | no | `number \| null` | default: null; minimum: 1 |

## PipelineSettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| enabled | no | `boolean` | default: true |
| intent | no | `"auto" \| "always" \| "off"` | default: "auto" |
| intent_model_ref | no | `(string \| null)` | default: null |
| verification | no | `Schemas["VerificationSettings"]` |  |

## IntentDecision

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| acceptance_outcomes | no | `Array<Schemas["UserOutcome"]>` | User-visible acceptance outcomes selected before implementation. Older saved decisions may omit this field.; maxItems: 16 |
| intent | yes | `"code_change" \| "question" \| "debug" \| "research"` |  |
| complexity | yes | `"simple" \| "moderate" \| "complex"` |  |
| estimated_files | yes | `number` | minimum: 0; maximum: 100000 |
| needs_verification | yes | `boolean` | Whether the requested work needs additional post-execution acceptance. Read-only inspection, explanation or evidence gathering is the primary work itself; delegating that work does not by itself require a second review. |
| independent_verification | no | `boolean` | Whether the user or project explicitly requires a separate independent acceptance review after the primary work. Asking a child to perform the primary read-only analysis is not itself an additional independent acceptance requirement.; default: false |
| verification_risks | no | `Array<"permissions" \| "credentials" \| "isolation" \| "data_integrity" \| "recovery" \| "destructive_effects">` | Requested sensitive behavior changes that strengthen verification requirements.; default: [] |
| reason | yes | `string` | minLength: 1; maxLength: 2048 |

## UserOutcome

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| requirement | yes | `string` | One independently verifiable result promised to the user, derived from the request before inspecting implementation tests. Separate required screens and operations.; minLength: 1; maxLength: 1024 |
| kind | yes | `"behavior" \| "touch" \| "navigation" \| "editing" \| "transaction" \| "data_semantics" \| "backup_restore" \| "appearance" \| "documentation"` | touch: a requested touchscreen action and its visible result, separate from keyboard and mouse controls; navigation: reach a required view from the actual entry; editing: update existing record fields and reopen them; transaction: commit a business action such as a sale or refund and check resulting balances or records, not transient input fields. Separate record editing from transactions; data_semantics: reject invalid values of the correct primitive type and accept valid boundaries; backup_restore: restore persisted records from the promised browser JSON backup after local corruption; appearance: rendered layout; documentation: inspected prose only; behavior: other executed functionality. |
| viewports | yes | `Array<"desktop" \| "narrow">` | Use desktop and narrow for UI outcomes requested on computers and phones. Each becomes a separate obligation. Leave empty for outcomes independent of layout.; maxItems: 2 |
| persistent | yes | `boolean` | Whether saved progress, edited fields or a committed result must survive reload. |

## OutcomeRequirement

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | pattern: "^criterion:[a-f0-9]{64}$" |
| requirement | yes | `string` | minLength: 1; maxLength: 2048 |
| kind | yes | `"behavior" \| "touch" \| "navigation" \| "editing" \| "transaction" \| "data_semantics" \| "backup_restore" \| "appearance" \| "documentation"` |  |
| viewport | no | `"any" \| "desktop" \| "narrow"` | default: "any" |
| persistent | no | `boolean` | default: false |

## Operation

Additional properties: true. Conditional definitions: oneOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| invocation_id | no | `(Schemas["Id"] \| null)` |  |
| generation | no | `(number \| null)` |  |
| action_digest | yes | `Schemas["Digest"]` |  |
| normalized_action | yes | `Schemas["JsonObject"]` |  |
| target | yes | `Schemas["JsonObject"]` |  |
| execution_context | yes | `Schemas["ExecutionContext"]` |  |
| status | yes | `"not_started" \| "running" \| "succeeded" \| "failed" \| "unknown"` |  |
| result | no | `Schemas["JsonValue"]` |  |
| edited_from_approval_id | no | `string \| null` | The superseded approval whose edited arguments produced this operation. |
| permission_epoch | no | `number` | default: 0; minimum: 0 |

## OperationResolution

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | no | `string \| null` | Check the supplied database generation before evidence preparation, replay and commit.; default: null; minLength: 1 |
| expected_version | yes | `number` | minimum: 1 |
| action_digest | yes | `Schemas["Digest"]` |  |
| outcome | yes | `"confirmed_succeeded" \| "confirmed_not_executed" \| "abort"` |  |
| evidence_artifact_ids | yes | `Array<Schemas["Id"]>` | minItems: 1 |
| result | no | `Schemas["JsonValue"]` | For confirmed_succeeded on a Gist or Git job operation, a matching ShareJobResult or GitJobResult is required. The receipt must match the frozen preview visibility or Git operation, branch and expected resulting head. Invalid receipts return 422 without changing the unknown operation. MCP tool results require artifact_id referencing a valid native ToolMessage named for the operation's tool_id. MCP rounds also require a boolean input_required and an artifact containing CallToolResult or supported InputRequiredResult elicitations. SDK field names and protocol aliases are accepted. State-only continuation, sampling and roots results are unsupported by the selected adapter. Referenced bytes are verified and known tool origins must belong to this operation. Result artifacts are retained alongside evidence. Reviewed-change apply operations require exactly file_id, status=applied and after_state matching the frozen ChangeFile, including JSON value types. Managed processes accept null as an explicit unknown observation; otherwise process_id, exit_code, termination_reason, stdout_artifact_id and stderr_artifact_id are required. Exit codes are integers or null, and output references are artifact identifiers or null. Optional snapshot identifiers must match the frozen command and identify retained snapshots owned by this operation and working-copy workspace, with a verified manifest artifact and every file's bytes. Missing references may be omitted independently; supplied references never silently degrade. Supplied outputs must be readable and verified. Known process outputs must be complete and match the process and stream. Uploaded logs are published as immutable process outputs with reconciled_from provenance. The response contains the canonical result and may differ from input. Copy file tools require a matching operation_id, path, status=succeeded, digest and all six before/after snapshot and artifact reference fields. Directory deletion also requires matching before_tree_digest and integer deleted_entries. Snapshot status defaults to complete. Available snapshots must belong to this operation and workspace; all manifest bytes and frozen changed-file states are verified. Explicit snapshot_status=unavailable requires at least one side with all three references null; other sides remain verified. Reconciliation never recaptures, invents or restores missing snapshots. It preserves the gap and does not repeat the file effect. Verified snapshot dependencies receive retention pins. External-file receipts require exactly operation_id, path, root_path, status=succeeded, digest and both before_file_artifact_id/after_file_artifact_id fields, plus optional artifact_status. Identity and roots match the frozen target. Original bytes match expected_digest; writes match frozen UTF-8/Base64 content, and edits are recomputed when original bytes are available. Deletion has a null digest and after reference; creation has a null before reference. Artifact status defaults to complete. Explicit artifact_status=unavailable requires a null reference for an otherwise existing file side; supplied sides remain verified. Missing original edit bytes prevent full transformation verification; the resulting digest remains a human attestation. Known tool artifacts match operation, run and before/after file_stage. Uploaded evidence receives canonical tool artifact IDs with reconciled_from provenance. Reconciliation does not read or modify the current external file. |
| note | yes | `string` | minLength: 1 |

## UnknownOperationReference

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `Schemas["Id"]` |  |
| created_at | yes | `string` | format: "date-time" |
| version | yes | `number` | minimum: 1 |
| generation | yes | `number` | minimum: 1 |
| action_digest | yes | `Schemas["Digest"]` |  |
| tool | no | `string \| null` | default: null |

## UnknownOperationPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1 |
| has_running_operations | no | `boolean` | A native operation or its owned process is still executing and prevents continuation.; default: false |
| items | yes | `Array<Schemas["UnknownOperationReference"]>` |  |
| next_cursor | no | `string \| null` | default: null |

## Approval

Additional properties: true. Conditional definitions: oneOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| continuation_job_id | no | `(string \| null)` | Durable job that verifies the original checkpoint before admitting continuation. |
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| operation_id | yes | `Schemas["Id"]` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | no | `(number \| null)` |  |
| interrupt_ref | no | `(string \| null)` |  |
| request_version | yes | `number` | minimum: 1 |
| action_digest | yes | `Schemas["Digest"]` |  |
| normalized_action | yes | `Schemas["JsonObject"]` |  |
| target | yes | `Schemas["JsonObject"]` |  |
| high_risk | yes | `boolean` |  |
| allowed_decisions | yes | `Array<"approve" \| "reject" \| "edit">` |  |
| allowed_grant_scopes | yes | `Array<"none" \| "session" \| "workspace" \| "user">` |  |
| status | yes | `"pending" \| "approved" \| "rejected" \| "superseded" \| "expired"` |  |
| expires_at | yes | `(string \| null)` |  |
| editable_tool_name | no | `string \| null` | The fixed tool name; editing cannot select another tool. |
| editable_args | no | `{ [key: string]: unknown } \| null` | Complete editable arguments, available only when edit is offered. |
| argument_schema | no | `{ [key: string]: unknown } \| null` | Frozen JSON Schema for edited_args. Runtime validation and permission checks still apply. |
| edited_from_approval_id | no | `string \| null` | The previous approval in this edit chain. |

## ApprovalDecision

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_version | yes | `number` | minimum: 1 |
| decision | yes | `"approve" \| "reject" \| "edit"` |  |
| action_digest | yes | `Schemas["Digest"]` |  |
| edited_args | no | `(Schemas["JsonObject"] \| null)` |  |
| grant_scope | no | `"none" \| "session" \| "workspace" \| "user"` | default: "none" |

## ApprovalDecisionResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| approval | yes | `Schemas["Approval"]` |  |
| grant_id | yes | `(Schemas["Id"] \| null)` |  |
| new_approval_id | yes | `(Schemas["Id"] \| null)` |  |
| resume_queued | yes | `boolean` |  |

## Grant

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| scope | yes | `Schemas["Scope"]` |  |
| scope_id | yes | `Schemas["Id"]` |  |
| fingerprint | yes | `Schemas["Digest"]` |  |
| target | yes | `Schemas["JsonObject"]` |  |
| execution_context | yes | `Schemas["ExecutionContext"]` |  |
| source_grant_id | no | `(Schemas["Id"] \| null)` |  |
| revoked_at | yes | `(string \| null)` |  |
| expires_at | yes | `(string \| null)` |  |

## Process

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| joint_browser | no | `(Schemas["HyperBrowserObservation"] \| null)` |  |
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| invocation_id | no | `(Schemas["Id"] \| null)` |  |
| operation_id | yes | `Schemas["Id"]` |  |
| generation | yes | `(number \| null)` |  |
| execution_context | yes | `Schemas["ExecutionContext"]` |  |
| command_digest | yes | `Schemas["Digest"]` |  |
| status | yes | `"starting" \| "running" \| "stopping" \| "exited" \| "failed" \| "recovery_required"` |  |
| started_at | no | `(string \| null)` |  |
| finished_at | no | `(string \| null)` |  |
| exit_code | yes | `(number \| null)` |  |
| termination_reason | yes | `("completed" \| "cancelled" \| "timeout" \| "budget" \| "error" \| "unknown" \| null)` |  |
| stdout_artifact_id | yes | `(Schemas["Id"] \| null)` |  |
| stderr_artifact_id | yes | `(Schemas["Id"] \| null)` |  |
| output_cursor | yes | `(Schemas["Cursor"] \| null)` |  |

## ProcessStop

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_version | yes | `number` | minimum: 1 |
| expected_generation | yes | `(number \| null)` |  |
| reason | no | `string` |  |

## WorkingCopy

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| workspace_id | yes | `Schemas["Id"]` |  |
| session_id | yes | `Schemas["Id"]` |  |
| root_path | yes | `string` |  |
| storage_mode | no | `"workspace"` | default: "workspace" |
| kind | yes | `"worktree" \| "snapshot"` |  |
| base_snapshot_id | yes | `Schemas["Id"]` |  |
| base_head | no | `(string \| null)` |  |
| status | yes | `"preparing" \| "ready" \| "failed" \| "unavailable"` |  |
| job_id | yes | `Schemas["Id"]` |  |
| captured_at | yes | `(string \| null)` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |
| capture_job_id | no | `(string \| null)` | default: null |
| initial_snapshot_id | no | `(string \| null)` | default: null |

## ChangeFile

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | minLength: 1 |
| path | yes | `string` |  |
| old_path | no | `(string \| null)` | default: null |
| kind | yes | `"add" \| "modify" \| "delete" \| "rename" \| "binary"` |  |
| before_hash | yes | `(string \| null)` |  |
| after_hash | yes | `(string \| null)` |  |
| binary | no | `boolean` | default: false |
| before_state | yes | `(Schemas["FileState"] \| null)` |  |
| after_state | yes | `(Schemas["FileState"] \| null)` |  |
| dependency_file_ids | no | `Array<string>` |  |
| diff_artifact_id | no | `(string \| null)` | default: null |
| before_artifact_id | no | `(string \| null)` | default: null |
| after_artifact_id | no | `(string \| null)` | default: null |
| diff_omitted_reason | no | `("binary" \| "size_limit" \| "line_limit" \| "metadata_only" \| null)` | default: null |

## ChangeSet

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | minLength: 1 |
| version | no | `number` | default: 1; minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| working_copy_id | yes | `string` |  |
| base_snapshot_id | yes | `string` |  |
| proposal_snapshot_id | yes | `string` |  |
| digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| status | yes | `"ready"` |  |
| file_count | yes | `number` | minimum: 0 |

## ChangeSetCreate

Default to the current rolling baseline. refresh_target_base explicitly captures the original directory as a new baseline without writing project files; it cannot be combined with base_snapshot_id.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| base_snapshot_id | no | `(string \| null)` | default: null |
| refresh_target_base | no | `boolean` | default: false |

## GitOperationCreate

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| action | yes | `"commit" \| "push" \| "pull"` |  |
| target | yes | `string` | Registered workspace repository or working-copy ID. |
| branch | yes | `string` | minLength: 1 |
| expected_head | yes | `string` | minLength: 1 |
| message | no | `string` | minLength: 1 |
| remote | no | `string` |  |
| force | no | `boolean` | default: false |

## OperationPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Operation"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## ApprovalPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Approval"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## GrantPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Grant"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## ProcessPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Process"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## BrowserScreenshot

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| step | yes | `number` | minimum: 0 |
| artifact_id | yes | `string` | minLength: 1 |
| digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| filename | yes | `string` | minLength: 1 |
| media_type | yes | `"image/png" \| "image/jpeg"` |  |

## BrowserReportReference

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| run_id | yes | `string` | minLength: 1 |
| generation | yes | `number` | minimum: 1 |
| process_id | yes | `string` | minLength: 1 |
| report_artifact_id | yes | `string` | minLength: 1 |

## BrowserScreenshots

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["BrowserScreenshot"]>` |  |

## ChangeSetPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["ChangeSet"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## ChangeFilePage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["ChangeFile"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## AgentDefinition

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | yes | `string` | minLength: 1 |
| type | yes | `"main" \| "sub"` |  |
| description | no | `string` | default: "" |
| extends | no | `"builtin"` |  |
| system_prompt | no | `string` | default: "" |
| model_ref | no | `(string \| null)` | default: null |
| tools | no | `Array<string>` | uniqueItems: true |
| skills | no | `Array<string>` | uniqueItems: true |
| delegation | no | `Schemas["DelegationPolicy"]` |  |
| permission | no | `"workspace_readonly" \| "workspace_full" \| "full"` | default: "workspace_full" |

## Agent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| definition | yes | `Schemas["AgentDefinition"]` |  |
| source | yes | `Schemas["ResourceSource"]` |  |
| enabled | yes | `boolean` |  |
| effective_tools | yes | `Array<string>` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## AgentCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| definition | yes | `Schemas["AgentDefinition"]` |  |
| write_scope | yes | `Schemas["WriteScope"]` |  |
| enabled | no | `boolean` | default: true |

## AgentPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| definition | no | `Schemas["AgentDefinition"]` |  |
| enabled | no | `boolean` |  |

## ModelMetadataSource

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"provider" \| "sdk"` |  |
| label | yes | `string` | minLength: 1 |
| version | no | `(string \| null)` | default: null |
| fields | yes | `Array<string>` |  |

## DiscoveredModel

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"discovered"` |  |
| name | yes | `string` | minLength: 1 |
| display_name | no | `(string \| null)` | default: null |
| created_at | no | `(string \| null)` | default: null |
| max_input_tokens | no | `(number \| null)` | default: null |
| max_output_tokens | no | `(number \| null)` | default: null |
| context_window_tokens | no | `(number \| null)` | default: null |
| context_window_kind | no | `("shared" \| "input" \| null)` | default: null |
| vision | no | `(boolean \| null)` | default: null |
| tool_calling | no | `(boolean \| null)` | default: null |
| structured_output | no | `(boolean \| null)` | default: null |
| reasoning | no | `(boolean \| null)` | default: null |
| reasoning_effort_levels | no | `(Array<string> \| null)` | default: null |
| reasoning_effort_default | no | `(string \| null)` | default: null |
| image_media_types | no | `(Array<string> \| null)` | default: null |
| input_modalities | no | `(Array<string> \| null)` | default: null |
| output_modalities | no | `(Array<string> \| null)` | default: null |
| metadata_sources | no | `Array<Schemas["ModelMetadataSource"]>` |  |
| capability_source | no | `"discovered"` | default: "discovered" |
| source | no | `"provider"` | default: "provider" |

## ModelProfile

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | yes | `string` | minLength: 1 |
| context_window_tokens | yes | `number` | Declared context capacity; context_window_kind specifies shared input/output or independent input.; minimum: 1 |
| context_window_kind | no | `"shared" \| "input"` | Unknown capabilities use conservative shared-window semantics.; default: "shared" |
| max_output_tokens | yes | `number` | Maximum output tokens supported by the model for a single request.; minimum: 1 |
| vision | yes | `boolean` | User-declared image input capability; overrides static integration metadata. |
| tool_calling | yes | `boolean` |  |
| structured_output | yes | `boolean` |  |
| reasoning | no | `boolean` | User-declared reasoning capability. Required to enable effort settings.; default: false |
| reasoning_effort | no | `(string \| null)` | Requested effort for this model; omission uses the provider default.; default: null |
| reasoning_effort_levels | no | `Array<string>` | User-declared supported levels. Empty means unknown, not unsupported.; default: []; uniqueItems: true |
| image_media_types | no | `Array<string>` |  |
| capability_source | no | `"declared" \| "discovered" \| "tested"` |  |

## EmbeddingProfile

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| base_url | yes | `string` | format: "uri" |
| model | yes | `string` | minLength: 1 |
| dimensions | yes | `number` | Expected vector and Store index width, validated against the response.; minimum: 1 |
| request_dimensions | no | `(number \| null)` | Optional API dimensions parameter. When set, must equal dimensions; omitted or null sends no parameter. |
| credential_ref | no | `(Schemas["Id"] \| null)` |  |

## ProviderIntegration

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | pattern: "^[a-z0-9][a-z0-9-]{0,79}$" |
| name | yes | `string` |  |
| built_in | no | `true` | default: true |
| kind | yes | `"native_sdk" \| "protocol" \| "alias"` |  |
| package | yes | `string` | Native integration package identity, not an installation instruction or proof of dependency compatibility. |
| import_path | yes | `string` |  |
| documentation_url | yes | `string` | format: "uri" |
| implementation_status | yes | `"available" \| "pending"` | Adapter implementation status, not installed credentials, service readiness, or online verification. |
| supported_protocols | yes | `Array<"openai_chat" \| "openai_responses" \| "anthropic_messages" \| "google_genai" \| "ollama_chat" \| "cohere_chat" \| "contextual_generate" \| "runpod_jobs" \| "kinetica_sql" \| "google_vertex" \| "anthropic_vertex" \| "bedrock_converse" \| "watsonx_chat" \| "oci_chat" \| "oci_deployment" \| "apple_foundation" \| "kalibr_router" \| "spendguard">` | Currently executable managed protocols. Empty for pending adapters; no silent protocol substitution. |
| default_base_urls | no | `{ [key: string]: string }` | Suggested public roots, never automatically contacted or substituted for explicit configuration. |
| alias_of | no | `(string \| null)` | default: null |
| constraints | no | `Array<string>` |  |

## ProviderIntegrationCatalog

Complete bounded builtin type catalog; no pagination, SDK import, model discovery, or network request.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| revision | yes | `string` |  |
| source_url | yes | `string` | format: "uri" |
| items | yes | `Array<Schemas["ProviderIntegration"]>` |  |

## AzureOpenAIOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| api_version | yes | `string` | pattern: "^\\d{4}-\\d{2}-\\d{2}(?:-preview)?$" |

## ShroudOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| agent_id | yes | `string` | pattern: "^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$" |
| upstream_provider | yes | `string` | pattern: "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$" |

## CloudflareOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| account_id | yes | `string` | pattern: "^[a-f0-9]{32}$" |

## ProviderDefinition

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | yes | `string` | minLength: 1 |
| protocol | yes | `"openai_chat" \| "openai_responses" \| "anthropic_messages" \| "google_genai" \| "ollama_chat" \| "cohere_chat" \| "contextual_generate" \| "runpod_jobs" \| "kinetica_sql" \| "google_vertex" \| "anthropic_vertex" \| "bedrock_converse" \| "watsonx_chat" \| "oci_chat" \| "oci_deployment" \| "apple_foundation" \| "kalibr_router" \| "spendguard"` |  |
| integration_id | no | `(string \| null)` | Optional builtin selection; omission keeps the custom protocol configuration.; default: null |
| sdk_runtime_ref | no | `(string \| null)` | Immutable installed SDK environment reference for worker integrations.; default: null |
| base_url | yes | `string` | format: "uri" |
| azure_openai | no | `(Schemas["AzureOpenAIOptions"] \| null)` | Required only for AzureChatOpenAI. Model profile names identify deployments.; default: null |
| shroud | no | `(Schemas["ShroudOptions"] \| null)` | Required only for 1Claw; credential_ref identifies its agent API key.; default: null |
| cloudflare | no | `(Schemas["CloudflareOptions"] \| null)` | Required only for Cloudflare Workers AI; identifies the account route.; default: null |
| credential_ref | no | `(string \| null)` | default: null |
| watsonx | no | `(Schemas["WatsonxOptions"] \| null)` | default: null |
| oci | no | `(Schemas["OCIOptions"] \| null)` | default: null |
| cloud_identity | no | `(Schemas["CloudIdentityOptions"] \| null)` | default: null |
| kalibr | no | `(Schemas["KalibrOptions"] \| null)` | default: null |
| spendguard | no | `(Schemas["SpendGuardOptions"] \| null)` | default: null |
| bedrock | no | `(Schemas["BedrockOptions"] \| null)` | Required only for ChatBedrock; selects the explicit AWS region.; default: null |
| vertex | no | `(Schemas["VertexOptions"] \| null)` | Required only for Vertex; freezes project, region, and API version.; default: null |
| abso | no | `(Schemas["AbsoOptions"] \| null)` | Required only for ChatAbso; selects both upstream routing candidates.; default: null |
| model_profiles | yes | `Array<Schemas["ModelProfile"]>` |  |
| embedding_profile | no | `(Schemas["EmbeddingProfile"] \| null)` | default: null |
| fallback_model_refs | no | `Array<string>` |  |

## Provider

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| definition | yes | `Schemas["ProviderDefinition"]` |  |
| source | yes | `Schemas["ResourceSource"]` |  |
| enabled | yes | `boolean` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## ProviderCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| definition | yes | `Schemas["ProviderDefinition"]` |  |
| write_scope | yes | `Schemas["WriteScope"]` |  |
| enabled | no | `boolean` | default: false |

## ProviderPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| definition | no | `Schemas["ProviderDefinition"]` |  |
| enabled | no | `boolean` |  |

## ProviderTest

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| model_ref | no | `string` |  |
| test_kind | no | `"chat" \| "embedding"` | default: "chat" |

## OAuthTokenValue

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| access_token | yes | `string` | minLength: 1; writeOnly: true |
| refresh_token | no | `string` | minLength: 1; writeOnly: true |
| expires_at | no | `string` | An explicit timezone is required. Omit when unknown; null and numeric timestamps are rejected.; format: "date-time" |
| scopes | no | `Array<string>` |  |

## CredentialKind

Type: `"provider_api_key" \| "mcp_token" \| "mcp_oauth" \| "search_api_key" \| "github_token"`.

## KeyringCredentialCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source | yes | `"system_keyring"` |  |
| kind | yes | `Schemas["CredentialKind"]` |  |
| write_scope | yes | `Schemas["WriteScope"]` |  |
| label | no | `string` |  |
| secret | yes | `(string \| Schemas["OAuthTokenValue"])` | writeOnly: true |

## EnvironmentCredentialCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source | yes | `"env"` |  |
| kind | yes | `Schemas["CredentialKind"]` |  |
| write_scope | yes | `Schemas["WriteScope"]` |  |
| label | no | `string` |  |
| env_var | yes | `string` | pattern: "^[A-Za-z_][A-Za-z0-9_]*$" |

## CredentialCreate

Type: `(Schemas["KeyringCredentialCreate"] \| Schemas["EnvironmentCredentialCreate"])`.

## Credential

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| source | yes | `"system_keyring" \| "env"` |  |
| kind | yes | `Schemas["CredentialKind"]` |  |
| label | no | `string` |  |
| env_var | no | `(string \| null)` |  |
| status | yes | `"available" \| "system_keyring_unavailable" \| "env_missing" \| "unavailable" \| "revoked"` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## SkillDefinition

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | yes | `string` | minLength: 1; maxLength: 64; pattern: "^[a-z0-9]+(?:-[a-z0-9]+)*$" |
| description | yes | `string` | minLength: 1; maxLength: 1024 |
| body | yes | `string` |  |
| license | no | `string` |  |
| compatibility | no | `string` | minLength: 1; maxLength: 500 |
| metadata | no | `{ [key: string]: string }` |  |
| allowed_tools | no | `Array<string>` |  |
| when_to_use | no | `string` |  |

## Skill

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| definition | yes | `Schemas["SkillDefinition"]` |  |
| source | yes | `Schemas["ResourceSource"]` |  |
| enabled | yes | `boolean` |  |
| resource_paths | yes | `Array<string>` |  |
| overridden_sources | no | `Array<Schemas["ResourceSource"]>` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## SkillCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| definition | yes | `Schemas["SkillDefinition"]` |  |
| write_scope | yes | `Schemas["WriteScope"]` |  |
| enabled | no | `boolean` | default: true |

## SkillPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| definition | no | `Schemas["SkillDefinition"]` |  |
| enabled | no | `boolean` |  |

## SkillValidation

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| definition | yes | `Schemas["SkillDefinition"]` |  |
| directory_name | no | `string` |  |

## ImportPlanCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source_ref | yes | `Schemas["SourceReference"]` |  |
| write_scope | yes | `Schemas["WriteScope"]` |  |
| conflict_policy | no | `"reject" \| "rename"` | default: "reject" |

## InstallationPlan

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| kind | yes | `"skill" \| "plugin"` |  |
| source_ref | yes | `Schemas["SourceReference"]` |  |
| digest | yes | `Schemas["Digest"]` |  |
| write_scope | yes | `Schemas["WriteScope"]` |  |
| components | yes | `Array<Schemas["ResourceSource"]>` |  |
| dependencies | yes | `Array<string>` |  |
| permissions | yes | `Array<string>` |  |
| approval_ids | yes | `Array<Schemas["Id"]>` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |
| expires_at | yes | `string` | format: "date-time" |
| status | yes | `"ready" \| "awaiting_approval" \| "approved" \| "executing" \| "completed" \| "failed" \| "expired"` |  |
| job_id | no | `(Schemas["Id"] \| null)` |  |
| archive_artifact_id | no | `(Schemas["Id"] \| null)` |  |

## InstallationExecute

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| plan_digest | yes | `Schemas["Digest"]` |  |
| expected_version | yes | `number` | minimum: 1 |

## Plugin

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| name | yes | `string` |  |
| package_version | yes | `string` |  |
| package_digest | yes | `Schemas["Digest"]` |  |
| source | yes | `Schemas["ResourceSource"]` |  |
| enabled | yes | `boolean` |  |
| environment_id | no | `(Schemas["Id"] \| null)` |  |
| components | yes | `Array<Schemas["ResourceSource"]>` |  |
| status | yes | `"installed" \| "disabled" \| "unavailable"` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## PluginPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| enabled | yes | `boolean` |  |

## McpAuthConfig

Type: `({ "type": "none" } \| { "type": "bearer"; "credential_ref": Schemas["Id"] } \| { "type": "oauth2"; "credential_ref"?: (Schemas["Id"] \| null); "scopes"?: Array<string>; "client_id"?: string; "authorization_url"?: string; "token_url"?: string; "pkce"?: true })`.

## NetworkTarget

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| host | yes | `string` | Exact DNS hostname or IP address. URLs and wildcards are rejected; hostnames are normalized before review.; minLength: 1; maxLength: 253 |
| port | yes | `number` | minimum: 1; maximum: 65535 |
| allow_private | no | `boolean` | Explicitly allow private or loopback addresses for this destination; isolated shell requests require one-off high-risk review.; default: false |

## StdioConnectionConfig

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| transport | yes | `"stdio"` |  |
| command | yes | `string` | minLength: 1 |
| args | no | `Array<string>` |  |
| env | no | `{ [key: string]: string }` |  |
| cwd | no | `string` |  |
| execution_mode | yes | `Schemas["ExecutionMode"]` |  |
| trusted_host | no | `boolean` | default: false |
| workspace_access | no | `"workspace_readonly" \| "workspace_full"` | Isolated stdio mount ceiling; writable mounts require writable session and agent permissions. Trusted host processes are not OS-sandboxed by this field.; default: "workspace_readonly" |
| network_targets | no | `Array<Schemas["NetworkTarget"]>` | Reviewed egress destinations for isolated stdio. Empty means no outbound proxy.; default: []; maxItems: 64 |

## HttpConnectionConfig

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| transport | yes | `"streamable_http" \| "sse"` |  |
| url | yes | `string` | format: "uri" |
| headers | no | `{ [key: string]: string }` |  |
| auth | yes | `Schemas["McpAuthConfig"]` |  |

## McpConnectionConfig

Type: `(Schemas["StdioConnectionConfig"] \| Schemas["HttpConnectionConfig"])`.

## McpServer

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| name | yes | `string` |  |
| description | no | `string` |  |
| connection | yes | `Schemas["McpConnectionConfig"]` |  |
| source | yes | `Schemas["ResourceSource"]` |  |
| enabled | yes | `boolean` |  |
| authorization_status | yes | `"not_required" \| "required" \| "pending" \| "authorized" \| "failed"` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## McpServerCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | yes | `string` | minLength: 1 |
| description | no | `string` |  |
| connection | yes | `Schemas["McpConnectionConfig"]` |  |
| write_scope | yes | `Schemas["WriteScope"]` |  |
| enabled | no | `boolean` | default: false |

## McpServerPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | no | `string` | minLength: 1 |
| description | no | `string` |  |
| connection | no | `Schemas["McpConnectionConfig"]` |  |
| enabled | no | `boolean` |  |

## McpConnection

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| server_id | yes | `Schemas["Id"]` |  |
| session_id | yes | `Schemas["Id"]` |  |
| execution_context | yes | `Schemas["ExecutionContext"]` |  |
| status | yes | `"disconnected" \| "connecting" \| "ready" \| "idle" \| "failed" \| "closing"` |  |
| protocol_version | no | `(string \| null)` |  |
| job_id | no | `(Schemas["Id"] \| null)` | Durable startup job, including connection approval and result reconciliation. |
| last_error | no | `(Schemas["Diagnostic"] \| null)` |  |

## McpConnectionCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| session_id | yes | `Schemas["Id"]` |  |
| execution_context | yes | `Schemas["ExecutionContext"]` |  |

## McpTool

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| server_id | yes | `Schemas["Id"]` |  |
| name | yes | `string` |  |
| qualified_name | yes | `string` |  |
| description | no | `string` |  |
| input_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | no | `(Schemas["JsonSchemaDocument"] \| null)` |  |
| enabled | yes | `boolean` |  |
| catalog_digest | yes | `Schemas["Digest"]` |  |
| catalog_approved | yes | `boolean` |  |
| annotations | no | `Schemas["JsonObject"]` |  |

## McpToolPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| enabled | yes | `boolean` |  |
| catalog_digest | yes | `Schemas["Digest"]` |  |

## AuthorizationCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| scopes | no | `Array<string>` | maxItems: 100 |
| session_id | no | `(Schemas["Id"] \| null)` |  |

## Authorization

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| server_id | yes | `Schemas["Id"]` |  |
| status | yes | `"pending" \| "authorized" \| "denied" \| "failed" \| "expired"` |  |
| authorization_url | yes | `(string \| null)` |  |
| expires_at | yes | `string` | format: "date-time" |
| credential_ref | yes | `(Schemas["Id"] \| null)` |  |
| callback_url | yes | `string` | Stable loopback callback URL for this server; the single-use state identifies the transaction.; format: "uri" |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## OAuthCallbackResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| authorization_id | yes | `Schemas["Id"]` |  |
| status | yes | `"authorized" \| "denied" \| "failed"` |  |
| message | yes | `string` |  |

## Memory

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| scope | yes | `"user" \| "workspace"` |  |
| scope_id | yes | `Schemas["Id"]` |  |
| content | yes | `string` |  |
| category | yes | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| confidence | yes | `number` | minimum: 0; maximum: 1 |
| source_ids | yes | `Array<Schemas["Id"]>` |  |
| source_digest | no | `(Schemas["Digest"] \| null)` |  |
| never_forget | yes | `boolean` |  |
| status | yes | `"active" \| "superseded" \| "expired"` |  |
| supersedes | no | `(Schemas["Id"] \| null)` |  |

## MemoryCreate

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| scope | no | `"user" \| "workspace"` |  |
| workspace_id | no | `(Schemas["Id"] \| null)` |  |
| session_id | no | `(Schemas["Id"] \| null)` |  |
| content | yes | `string` | minLength: 1 |
| category | yes | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| never_forget | no | `boolean` | default: false |

## MemoryPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| content | no | `string` | minLength: 1 |
| category | no | `"preference" \| "structure" \| "decision" \| "constraint"` |  |
| never_forget | no | `boolean` |  |
| status | no | `"active" \| "superseded" \| "expired"` |  |

## MemorySearch

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| query | yes | `string` | minLength: 1 |
| scope | yes | `"user" \| "workspace"` |  |
| workspace_id | no | `(Schemas["Id"] \| null)` |  |
| mode | no | `"auto" \| "keyword" \| "semantic"` | default: "auto" |
| limit | no | `number` | default: 5; minimum: 1; maximum: 100 |

## MemorySearchResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| mode | yes | `"keyword" \| "semantic"` |  |
| items | yes | `Array<{ "memory": Schemas["Memory"]; "score": (number \| null); [key: string]: unknown }>` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |
| usage | no | `Schemas["Usage"]` |  |

## Context

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| session_id | yes | `Schemas["Id"]` |  |
| invocation_id | no | `(Schemas["Id"] \| null)` |  |
| context_epoch | yes | `number` | minimum: 0 |
| model_ref | no | `(string \| null)` |  |
| message_ids | yes | `Array<Schemas["Id"]>` |  |
| memory_ids | yes | `Array<Schemas["Id"]>` |  |
| skill_names | yes | `Array<string>` |  |
| usage | yes | `Schemas["Usage"]` |  |
| max_input_tokens | yes | `(number \| null)` | Effective input allowance for this actual call, after reserving output for shared-window profiles. |
| context_window_tokens | no | `(number \| null)` | Shared context window for this actual call; null when model capacity is unavailable. |
| max_output_tokens | no | `(number \| null)` | Output limit used by this actual call, including reduced summary or intent limits. |
| reasoning_effort | no | `(string \| null)` | Requested effort for this actual call. Null means provider default or an older record; it does not report an unobserved provider decision.; default: null |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |
| attempt_id | no | `(Schemas["Id"] \| null)` |  |
| input_digest | no | `Schemas["Digest"]` |  |
| message_sources | no | `Array<Schemas["ContextSource"]>` |  |
| agent_sources | no | `Array<Schemas["ContextSource"]>` | Frozen agent and inherited builtin source versions used in the model input. |
| memory_sources | no | `Array<Schemas["ContextSource"]>` |  |
| skill_sources | no | `Array<Schemas["ContextSource"]>` | Frozen skill resource versions actually injected into this model input.; default: [] |
| instruction_sources | no | `Array<Schemas["ContextSource"]>` | Immutable artifacts containing applicable AGENTS.md instructions actually used.; default: [] |
| estimated_input_tokens | no | `(number \| null)` | Native message token estimate, separate from provider-reported usage. |
| checkpoint_sources | no | `Array<Schemas["CheckpointRef"]>` | default: [] |
| kind | no | `"observed" \| "projection"` | Actual model input or an explicit future projection returned by a control mutation. Read APIs return observed records only.; default: "observed" |

## CompressionPreview

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| preview_id | yes | `Schemas["Id"]` |  |
| context_version | yes | `number` | minimum: 1 |
| source_message_ids | yes | `Array<Schemas["Id"]>` |  |
| summary | yes | `string` |  |
| tokens_before | yes | `number` | minimum: 0 |
| tokens_after | yes | `number` | minimum: 0 |
| usage | no | `Schemas["Usage"]` |  |
| expires_at | yes | `string` | format: "date-time" |

## ContextCompression

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| action | yes | `"preview" \| "apply"` |  |
| expected_context_version | yes | `number` | minimum: 1 |
| preview_id | no | `Schemas["Id"]` |  |

## CompressionResult

Type: `({ "action": "preview"; "preview": Schemas["CompressionPreview"]; [key: string]: unknown } \| { "action": "apply"; "context": Schemas["Context"]; "effective_at"?: "next_turn" \| "next_model_call"; [key: string]: unknown })`.

## ContextClear

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_context_version | yes | `number` | minimum: 1 |

## ContextClearResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| context | yes | `Schemas["Context"]` |  |
| effective_at | yes | `"now" \| "next_turn"` |  |
| source_context_id | yes | `Schemas["Id"]` |  |

## Command

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | yes | `string` |  |
| description | yes | `string` |  |
| argument_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| available | yes | `boolean` |  |

## CommandExecute

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | yes | `"model" \| "tree" \| "fork" \| "export" \| "clear" \| "help" \| "agents" \| "skills" \| "mcp" \| "permissions" \| "goal"` |  |
| args | yes | `Schemas["JsonObject"]` |  |
| session_id | no | `(Schemas["Id"] \| null)` |  |
| expected_version | no | `number` | minimum: 1 |

## CommandResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"data" \| "run" \| "job" \| "preview"` |  |
| data | yes | `Schemas["JsonValue"]` |  |
| resource_url | yes | `(string \| null)` |  |

## CatalogItem

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `Schemas["Id"]` |  |
| name | yes | `string` |  |
| description | yes | `string` |  |
| qualified_name | no | `string` |  |
| available | yes | `boolean` |  |
| source | no | `Schemas["ResourceSource"]` |  |
| diagnostics | no | `Array<Schemas["Diagnostic"]>` | Diagnostics for this discovered catalog item.; default: [] |

## AgentPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Agent"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## ProviderPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Provider"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## ModelPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<(Schemas["ModelProfile"] \| Schemas["DiscoveredModel"])>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## SkillPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Skill"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## PluginPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Plugin"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## McpServerPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["McpServer"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## McpConnectionPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["McpConnection"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## McpToolPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["McpTool"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## MemoryPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Memory"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## CommandPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Command"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## CatalogPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["CatalogItem"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## ModelDiscover

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|

## Binding

Type: `({ "from": string } \| { "value": Schemas["JsonValue"] })`.

## ErrorPolicy

Type: `({ "mode": "pause" \| "terminate" } \| { "mode": "skip"; "replacement_output": Schemas["JsonValue"] })`.

## AgentNode

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| type | yes | `"agent"` |  |
| input_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| bindings | yes | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | no | `Schemas["Permission"]` |  |
| timeout_seconds | no | `number` | minimum: 1 |
| on_error | no | `Schemas["ErrorPolicy"]` |  |
| state_writes | no | `Schemas["JsonObject"]` |  |
| agent_ref | yes | `string` | minLength: 1 |
| model_ref | yes | `(string \| null)` |  |
| tools | yes | `Array<string>` |  |
| prompt | no | `string` |  |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |
| write_scope | no | `Schemas["AgentWriteScope"]` |  |

## BranchNode

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| type | yes | `"branch"` |  |
| input_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | no | `Schemas["JsonSchemaDocument"]` |  |
| bindings | yes | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | no | `Schemas["Permission"]` |  |
| timeout_seconds | no | `number` | minimum: 1 |
| on_error | no | `Schemas["ErrorPolicy"]` |  |
| state_writes | no | `Schemas["JsonObject"]` |  |
| rules | yes | `Array<{ "when": Schemas["JsonObject"]; "to": string }>` | minItems: 1 |
| default_to | yes | `string` | minLength: 1 |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |

## ApprovalNode

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| type | yes | `"approval"` |  |
| input_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| bindings | yes | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | no | `Schemas["Permission"]` |  |
| timeout_seconds | no | `number` | minimum: 1 |
| on_error | no | `Schemas["ErrorPolicy"]` |  |
| state_writes | no | `Schemas["JsonObject"]` |  |
| prompt | yes | `string` | minLength: 1 |
| decision_field | yes | `string` | minLength: 1 |
| on_reject | no | `"terminate" \| "pause"` | default: "terminate" |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |

## McpToolNode

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| type | yes | `"mcp_tool"` |  |
| input_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| bindings | yes | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | no | `Schemas["Permission"]` |  |
| timeout_seconds | no | `number` | minimum: 1 |
| on_error | no | `Schemas["ErrorPolicy"]` |  |
| state_writes | no | `Schemas["JsonObject"]` |  |
| server_ref | yes | `string` | minLength: 1 |
| tool_name | yes | `string` | minLength: 1 |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |

## SubgraphNode

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| type | yes | `"subgraph"` |  |
| input_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| bindings | yes | `{ [key: string]: Schemas["Binding"] }` |  |
| permission | no | `Schemas["Permission"]` |  |
| timeout_seconds | no | `number` | minimum: 1 |
| on_error | no | `Schemas["ErrorPolicy"]` |  |
| state_writes | no | `Schemas["JsonObject"]` |  |
| workflow_ref | yes | `string` | minLength: 1 |
| workflow_digest | yes | `Schemas["Digest"]` |  |
| join | no | `"all" \| "any"` | Required for multiple forward predecessors. Declared loop back edges are handled separately. |

## WorkflowNode

Type: `(Schemas["AgentNode"] \| Schemas["BranchNode"] \| Schemas["ApprovalNode"] \| Schemas["McpToolNode"] \| Schemas["SubgraphNode"])`.

## Edge

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| from | yes | `string` | minLength: 1 |
| to | yes | `string` | minLength: 1 |

## Loop

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `Schemas["Id"]` |  |
| counter | yes | `string` | minLength: 1 |
| entry | yes | `string` | minLength: 1 |
| back_edge | yes | `Schemas["Edge"]` |  |
| initial | no | `0` | default: 0 |
| max_iterations | yes | `number` | minimum: 1 |
| on_exhausted | no | `"pause"` | default: "pause" |

## Reducer

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"replace" \| "merge_disjoint" \| "unique_by_id"` |  |
| id_field | no | `string` | default: "id" |

## WorkflowDocument

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"zeek.workflow/1"` |  |
| id | yes | `Schemas["Id"]` |  |
| version | yes | `string` | minLength: 1 |
| $defs | no | `{ [key: string]: Schemas["JsonSchemaDocument"] }` |  |
| input_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| output_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| state_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| reducers | no | `{ [key: string]: Schemas["Reducer"] }` |  |
| nodes | yes | `{ [key: string]: Schemas["WorkflowNode"] }` |  |
| edges | yes | `Array<Schemas["Edge"]>` |  |
| loops | no | `Array<Schemas["Loop"]>` |  |
| entry | yes | `string` | minLength: 1 |
| output_bindings | yes | `{ [key: string]: Schemas["Binding"] }` |  |
| display | no | `Schemas["JsonObject"]` |  |
| initial_state | no | `{ [key: string]: unknown }` | Explicit initial user State. Must satisfy state_schema; schema defaults are not applied.; default: {} |

## Workflow

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| name | yes | `string` |  |
| description | yes | `string` |  |
| source | yes | `Schemas["ResourceSource"]` |  |
| enabled | yes | `boolean` |  |
| current_version_id | yes | `(Schemas["Id"] \| null)` |  |
| node_types | yes | `Array<"agent" \| "branch" \| "approval" \| "mcp_tool" \| "subgraph">` |  |
| template_document | no | `Schemas["WorkflowDocument"]` |  |

## WorkflowVersion

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| workflow_id | yes | `Schemas["Id"]` |  |
| document | yes | `Schemas["WorkflowDocument"]` |  |
| document_digest | yes | `Schemas["Digest"]` |  |
| compiled_graph_digest | yes | `Schemas["Digest"]` |  |
| resource_digests | yes | `{ [key: string]: Schemas["Digest"] }` |  |
| compiler_version | yes | `string` |  |

## WorkflowCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | yes | `string` | minLength: 1 |
| description | no | `string` |  |
| write_scope | yes | `Schemas["WriteScope"]` |  |
| document | yes | `Schemas["WorkflowDocument"]` |  |
| enabled | no | `boolean` | default: false |

## WorkflowPatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| name | no | `string` | minLength: 1 |
| description | no | `string` |  |
| enabled | no | `boolean` |  |

## WorkflowSource

Type: `({ "format": "json"; "document": Schemas["WorkflowDocument"] } \| { "format": "yaml"; "yaml": string })`.

## WorkflowVersionCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source | yes | `Schemas["WorkflowSource"]` |  |

## WorkflowValidation

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source | yes | `Schemas["WorkflowSource"]` |  |
| workspace_id | no | `(Schemas["Id"] \| null)` |  |

## WorkflowConversion

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| source | yes | `"conversation" \| "yaml" \| "graph"` |  |
| target | yes | `"yaml" \| "graph"` |  |
| session_id | no | `Schemas["Id"]` |  |
| through_message_id | no | `Schemas["Id"]` |  |
| yaml | no | `string` | minLength: 1 |
| document | no | `Schemas["WorkflowDocument"]` |  |

## WorkflowConversionResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| document | yes | `(Schemas["WorkflowDocument"] \| null)` |  |
| yaml | yes | `(string \| null)` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |
| inferred_dependencies | yes | `Array<string>` |  |
| requires_confirmation | yes | `true` |  |

## WorkflowRunCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| version_id | yes | `Schemas["Id"]` |  |
| session_id | yes | `Schemas["Id"]` |  |
| input | yes | `Schemas["JsonObject"]` |  |
| debug | no | `boolean` | default: false |
| busy_action | no | `"reject" \| "queue"` | default: "queue" |

## Breakpoint

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| graph_path | yes | `Array<string>` |  |
| node_id | yes | `string` | minLength: 1 |
| when | yes | `"before" \| "after"` |  |

## BreakpointSet

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| version | yes | `number` | minimum: 1 |
| breakpoints | yes | `Array<Schemas["Breakpoint"]>` |  |

## BreakpointsUpdate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| breakpoints | yes | `Array<Schemas["Breakpoint"]>` |  |

## DebugState

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| checkpoint_ref | yes | `Schemas["CheckpointRef"]` |  |
| superstep | yes | `number` | minimum: 0 |
| next_nodes | yes | `Array<string>` |  |
| values | yes | `Schemas["JsonObject"]` |  |
| editable_fields | yes | `Array<string>` |  |
| debug_capabilities | yes | `Array<"state" \| "step" \| "node_breakpoints" \| "update">` |  |

## DebugStep

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_version | yes | `number` | minimum: 1 |
| expected_generation | yes | `number` | minimum: 1 |
| checkpoint_ref | yes | `Schemas["CheckpointRef"]` |  |

## DebugUpdate

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_version | yes | `number` | minimum: 1 |
| expected_generation | yes | `number` | minimum: 1 |
| checkpoint_ref | yes | `Schemas["CheckpointRef"]` |  |
| mode | yes | `"update" \| "skip"` |  |
| values | no | `Schemas["JsonObject"]` |  |
| node_id | no | `string` | minLength: 1 |
| replacement_output | no | `Schemas["JsonValue"]` |  |

## WorkflowPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Workflow"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## WorkflowVersionPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["WorkflowVersion"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## RunEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| awaiting_children | no | `boolean` | Distinguishes a background-child wait from unchanged running heartbeats. |
| status | yes | `Schemas["RunStatus"]` |  |
| reason | no | `(string \| null)` |  |
| version | yes | `number` | minimum: 1 |

## RunEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"run.created" \| "run.status" \| "run.finished"` |  |
| payload | yes | `Schemas["RunEventPayload"]` |  |

## AttemptEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| model_ref | no | `(string \| null)` | Configured model used by this attempt; null for non-model attempts or unavailable model metadata. |
| attempt_id | yes | `Schemas["Id"]` |  |
| kind | yes | `"graph" \| "model" \| "tool"` |  |
| attempt_number | yes | `number` | minimum: 1 |
| status | yes | `"running" \| "succeeded" \| "failed" \| "cancelled"` |  |
| supersedes_attempt_id | no | `(Schemas["Id"] \| null)` |  |

## AttemptEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"attempt.started" \| "attempt.finished"` |  |
| payload | yes | `Schemas["AttemptEventPayload"]` |  |

## MessageDeltaEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| message_id | yes | `Schemas["Id"]` |  |
| block_id | yes | `Schemas["Id"]` |  |
| delta_index | yes | `number` | minimum: 0 |
| text | yes | `string` |  |

## MessageDeltaEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"message.delta" \| "reasoning.delta"` |  |
| payload | yes | `Schemas["MessageDeltaEventPayload"]` |  |

## MessageCompletedEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| message_id | yes | `Schemas["Id"]` |  |
| block_id | no | `Schemas["Id"]` |  |
| content_digest | yes | `Schemas["Digest"]` |  |
| message_url | yes | `string` | format: "uri-reference" |

## MessageCompletedEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"message.completed"` |  |
| payload | yes | `Schemas["MessageCompletedEventPayload"]` |  |

## MessageFailedEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| message_id | yes | `Schemas["Id"]` |  |
| error | yes | `Schemas["Diagnostic"]` |  |
| effective_attempt_id | no | `(Schemas["Id"] \| null)` |  |

## MessageFailedEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"message.failed"` |  |
| payload | yes | `Schemas["MessageFailedEventPayload"]` |  |

## ToolCallDeltaEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| message_id | no | `Schemas["Id"]` |  |
| block_id | no | `Schemas["Id"]` |  |
| tool_call_id | yes | `Schemas["Id"]` |  |
| operation_id | no | `(Schemas["Id"] \| null)` |  |
| tool_name | yes | `string` |  |
| delta_index | yes | `number` | minimum: 0 |
| arguments_delta | yes | `string` |  |
| arguments_reset | no | `boolean` | Replace the saved argument text when true; otherwise append arguments_delta.; default: false |
| source | no | `"stream" \| "final"` | Native incremental output or backfill from the completed model output. |

## ToolCallDeltaEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"tool_call.delta"` |  |
| payload | yes | `Schemas["ToolCallDeltaEventPayload"]` |  |

## ToolExecutionEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| tool_call_id | yes | `Schemas["Id"]` |  |
| operation_id | yes | `(Schemas["Id"] \| null)` | Null for read-only tools or calls rejected before a side-effect operation is registered. |
| tool_name | yes | `string` |  |
| status | yes | `"not_started" \| "running" \| "succeeded" \| "failed" \| "unknown"` |  |
| input | no | `Schemas["JsonObject"]` |  |
| output | no | `Schemas["JsonValue"]` |  |
| output_artifact_id | no | `(Schemas["Id"] \| null)` |  |
| error | no | `(Schemas["Diagnostic"] \| null)` |  |

## ToolExecutionEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"tool.execution"` |  |
| payload | yes | `Schemas["ToolExecutionEventPayload"]` |  |

## SubagentEventPayload

Type: `({ "kind": "invocation"; "invocation_id": Schemas["Id"]; "parent_invocation_id": (Schemas["Id"] \| null); "agent_name": (string \| null); "status": Schemas["RunStatus"]; "summary": (string \| null); "context_url": string } \| { "kind": "task"; "action": "cancel_requested"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "status": "queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"; "revision": number } \| ({ "kind": "message"; "action": "message_queued" \| "message_delivered"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "message_id": (Schemas["Id"] \| null); "message_cursor": number }))`.

## SubagentInvocationEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"invocation"` |  |
| invocation_id | yes | `Schemas["Id"]` |  |
| parent_invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| agent_name | yes | `(string \| null)` |  |
| status | yes | `Schemas["RunStatus"]` |  |
| summary | yes | `(string \| null)` |  |
| context_url | yes | `string` | format: "uri-reference" |

## SubagentTaskEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"task"` |  |
| action | yes | `"cancel_requested"` |  |
| task_id | yes | `Schemas["Id"]` |  |
| development_id | yes | `Schemas["Id"]` |  |
| status | yes | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` |  |
| revision | yes | `number` | minimum: 1 |

## SubagentMessageEventPayload

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"message"` |  |
| action | yes | `"message_queued" \| "message_delivered"` |  |
| task_id | yes | `Schemas["Id"]` |  |
| development_id | yes | `Schemas["Id"]` |  |
| message_id | yes | `(Schemas["Id"] \| null)` | The individually queued message ID; null for cumulative delivery confirmation. |
| message_cursor | yes | `number` | Queued message sequence or the durable checkpoint's cumulative delivery cursor.; minimum: 1 |

## SubagentEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"subagent.event"` |  |
| payload | yes | `Schemas["SubagentEventPayload"]` |  |

## PhaseEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| intent | no | `(Schemas["IntentDecision"] \| null)` |  |
| details | no | `{ [key: string]: unknown }` |  |
| phase | yes | `"context" \| "intent" \| "execute" \| "verify" \| "fix" \| "response"` |  |
| iteration | yes | `number` | minimum: 0 |
| status | yes | `"started" \| "completed" \| "skipped" \| "failed"` |  |
| reason | no | `(string \| null)` |  |
| generation | no | `number \| null` | default: null; minimum: 1 |

## PhaseEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"phase.change"` |  |
| payload | yes | `Schemas["PhaseEventPayload"]` |  |

## ApprovalEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| approval_id | yes | `Schemas["Id"]` |  |
| request_version | yes | `number` | minimum: 1 |
| operation_id | yes | `Schemas["Id"]` |  |
| action_digest | yes | `Schemas["Digest"]` |  |
| status | yes | `"pending" \| "approved" \| "rejected" \| "superseded" \| "expired"` |  |

## ApprovalEvent

Additional properties: true. Conditional definitions: oneOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"approval.request" \| "approval.resolved"` |  |
| payload | yes | `Schemas["ApprovalEventPayload"]` |  |

## InputRequestEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| question_id | yes | `Schemas["Id"]` |  |
| prompt | yes | `string` |  |
| input_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| reason | yes | `string` |  |

## InputRequestEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"input.request"` |  |
| payload | yes | `Schemas["InputRequestEventPayload"]` |  |

## InputProgressEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| input_id | yes | `Schemas["Id"]` |  |
| status | yes | `"pending" \| "applied" \| "rejected" \| "superseded"` |  |
| applied_generation | yes | `(number \| null)` |  |

## InputProgressEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"input.accepted" \| "input.applied"` |  |
| payload | yes | `Schemas["InputProgressEventPayload"]` |  |

## CheckpointEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| checkpoint_ref | yes | `Schemas["CheckpointRef"]` |  |
| superstep | yes | `number` | minimum: 0 |

## CheckpointEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"checkpoint.confirmed"` |  |
| payload | yes | `Schemas["CheckpointEventPayload"]` |  |

## RecoveryEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| operation_ids | yes | `Array<Schemas["Id"]>` |  |
| reason | yes | `string` |  |
| available_actions | yes | `Array<"reconcile" \| "resume" \| "abort">` |  |

## RecoveryEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"recovery.required"` |  |
| payload | yes | `Schemas["RecoveryEventPayload"]` |  |

## RunRecoveryChangedEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| operation_id | yes | `Schemas["Id"]` |  |
| operation_version | yes | `number` | minimum: 1 |
| operation_generation | yes | `number` | Generation that issued the original operation.; minimum: 1 |
| status | yes | `"unknown" \| "succeeded" \| "not_started" \| "failed"` |  |
| source | yes | `"user" \| "executor"` |  |

## RunRecoveryChangedEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"run.recovery.changed"` |  |
| payload | yes | `Schemas["RunRecoveryChangedEventPayload"]` |  |

## UsageEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| model_ref | no | `(string \| null)` | Configured model used by this attempt; null for non-model attempts or unavailable model metadata. |
| usage_record_id | yes | `Schemas["Id"]` |  |
| usage | yes | `Schemas["Usage"]` |  |
| cumulative | yes | `boolean` |  |

## UsageEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"token.usage"` |  |
| payload | yes | `Schemas["UsageEventPayload"]` |  |

## ContextEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| context_id | yes | `Schemas["Id"]` |  |
| version | yes | `number` | minimum: 1 |
| source_message_ids | no | `Array<Schemas["Id"]>` |  |
| tokens_before | no | `(number \| null)` |  |
| tokens_after | no | `(number \| null)` |  |

## ContextEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"context.changed" \| "context.compressed"` |  |
| payload | yes | `Schemas["ContextEventPayload"]` |  |

## MemoryEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| memory_id | yes | `Schemas["Id"]` |  |
| version | yes | `number` | minimum: 1 |
| action | yes | `"created" \| "updated" \| "deleted"` |  |
| namespace | no | `"coordination"` |  |

## MemoryEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"memory.changed"` |  |
| payload | yes | `Schemas["MemoryEventPayload"]` |  |

## ChangeSetEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| changeset_id | yes | `Schemas["Id"]` |  |
| version | yes | `number` | minimum: 1 |
| digest | yes | `Schemas["Digest"]` |  |
| status | yes | `string` |  |

## ChangeSetEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"changeset.changed"` |  |
| payload | yes | `Schemas["ChangeSetEventPayload"]` |  |

## ArtifactEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| artifact_id | yes | `Schemas["Id"]` |  |
| digest | yes | `Schemas["Digest"]` |  |
| media_type | yes | `string` |  |
| byte_length | yes | `number` | minimum: 0 |

## ArtifactEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"artifact.created"` |  |
| payload | yes | `Schemas["ArtifactEventPayload"]` |  |

## JobEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| job_id | yes | `Schemas["Id"]` |  |
| kind | no | `string` | Job kind at the recorded version. Older events may omit this field.; minLength: 1 |
| attempts | no | `number` | minimum: 0 |
| updated_at | no | `string` | format: "date-time" |
| working_copy_id | no | `Schemas["Id"]` |  |
| version | yes | `number` | minimum: 1 |
| status | yes | `Schemas["JobStatus"]` |  |
| result_url | no | `(string \| null)` |  |

## JobEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `Schemas["Id"]` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"job.status"` |  |
| payload | yes | `Schemas["JobEventPayload"]` |  |

## ProcessStatusEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| process_id | yes | `Schemas["Id"]` |  |
| version | yes | `number` | minimum: 1 |
| status | yes | `"starting" \| "running" \| "stopping" \| "exited" \| "failed" \| "recovery_required"` |  |
| exit_code | yes | `(number \| null)` |  |
| termination_reason | no | `(string \| null)` |  |

## ProcessStatusEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"process.status"` |  |
| payload | yes | `Schemas["ProcessStatusEventPayload"]` |  |

## ProcessOutputEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| process_id | yes | `Schemas["Id"]` |  |
| stream | yes | `"stdout" \| "stderr"` |  |
| output_offset | yes | `number` | minimum: 0 |
| text | yes | `string` |  |
| artifact_id | yes | `Schemas["Id"]` |  |

## ProcessOutputEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"process.output"` |  |
| payload | yes | `Schemas["ProcessOutputEventPayload"]` |  |

## McpStatusEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| server_id | yes | `Schemas["Id"]` |  |
| authorization_id | no | `Schemas["Id"]` |  |
| tool_id | no | `Schemas["Id"]` |  |
| connection_id | no | `(Schemas["Id"] \| null)` |  |
| version | yes | `number` | minimum: 1 |
| status | yes | `string` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## McpStatusEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"mcp.status"` |  |
| payload | yes | `Schemas["McpStatusEventPayload"]` |  |

## ConfigurationEventPayload

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_ids | no | `Array<Schemas["Id"]>` | Workspaces checked together when resource_kind is workspace_profile_checks.; minItems: 1; maxItems: 200; uniqueItems: true |
| resource_id | yes | `Schemas["Id"]` |  |
| resource_kind | yes | `string` |  |
| version | yes | `number` | minimum: 1 |
| config_digest | yes | `Schemas["Digest"]` |  |

## ConfigurationEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `(Schemas["Id"] \| null)` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"configuration.changed"` |  |
| payload | yes | `Schemas["ConfigurationEventPayload"]` |  |

## ServerEvent

One JSON data object inside an SSE frame. The transport remains text/event-stream, not a JSON array.

Type: `(Schemas["HyperContextEvent"] \| Schemas["HyperDispatchEvent"] \| Schemas["HyperObjectiveEvent"] \| Schemas["HyperInputEvent"] \| Schemas["HyperConversationEvent"] \| Schemas["HyperTaskEvent"] \| Schemas["HyperNotificationEvent"] \| Schemas["RunEvent"] \| Schemas["AttemptEvent"] \| Schemas["MessageDeltaEvent"] \| Schemas["MessageCompletedEvent"] \| Schemas["MessageFailedEvent"] \| Schemas["ToolCallDeltaEvent"] \| Schemas["ToolExecutionEvent"] \| Schemas["SubagentEvent"] \| Schemas["PhaseEvent"] \| Schemas["ApprovalEvent"] \| Schemas["InputRequestEvent"] \| Schemas["InputProgressEvent"] \| Schemas["CheckpointEvent"] \| Schemas["RecoveryEvent"] \| Schemas["RunRecoveryChangedEvent"] \| Schemas["UsageEvent"] \| Schemas["ContextEvent"] \| Schemas["MemoryEvent"] \| Schemas["ChangeSetEvent"] \| Schemas["ArtifactEvent"] \| Schemas["JobEvent"] \| Schemas["ProcessStatusEvent"] \| Schemas["ProcessOutputEvent"] \| Schemas["McpStatusEvent"] \| Schemas["ConfigurationEvent"] \| Schemas["WorkflowNodeEvent"] \| Schemas["FileChangeEvent"])`.

## WorkspaceImportJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"workspace_import"` |  |
| workspace_id | yes | `Schemas["Id"]` |  |
| imported_counts | yes | `{ [key: string]: number }` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## WorkspaceExportJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"workspace_export"` |  |
| artifact_id | yes | `Schemas["Id"]` |  |

## ForkJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"fork"` | default: "fork" |
| session_id | yes | `string` | minLength: 1 |
| working_copy_id | yes | `(string \| null)` |  |
| projection_boundary | yes | `(string \| null)` |  |
| root_path | no | `(string \| null)` | default: null |

## ExportJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"export"` |  |
| artifact_id | yes | `Schemas["Id"]` |  |
| format | yes | `Schemas["FormatSelection"]` |  |

## ShareJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"share"` |  |
| gist_id | yes | `string` |  |
| gist_url | yes | `string` | format: "uri" |
| visibility | yes | `"public" \| "secret"` |  |

## InstallationJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"installation"` |  |
| resource_kind | yes | `"skill" \| "plugin"` |  |
| installed_resource_id | yes | `Schemas["Id"]` |  |
| environment_id | yes | `(Schemas["Id"] \| null)` |  |

## GitJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"git"` |  |
| operation_id | yes | `Schemas["Id"]` |  |
| head | yes | `string` |  |
| branch | yes | `string` |  |
| diagnostics | no | `Array<Schemas["Diagnostic"]>` | Diagnostics observed while executing or restoring the Git operation.; default: [] |

## MemoryExtractionJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"memory_extraction"` |  |
| memory_ids | yes | `Array<Schemas["Id"]>` |  |
| source_digest | yes | `Schemas["Digest"]` |  |
| usage | no | `Schemas["Usage"]` |  |
| diagnostics | no | `Array<Schemas["Diagnostic"]>` |  |

## McpConnectionJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"mcp_connection"` |  |
| connection_id | yes | `Schemas["Id"]` |  |
| status | yes | `"ready" \| "disconnected"` | A reconciled historical startup can finish disconnected without repeating it. |

## IndexRebuild

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| index_name | yes | `"memory_keyword" \| "memory_semantic"` |  |
| scope | no | `"user" \| "workspace"` | default: "user" |
| workspace_id | no | `(string \| null)` | default: null |

## IndexRebuildCancel

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_version | yes | `number` | minimum: 1 |

## IndexRebuildJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | no | `"index_rebuild"` | default: "index_rebuild" |
| index_name | yes | `"memory_keyword" \| "memory_semantic"` |  |
| items_indexed | yes | `number` | minimum: 0 |
| items_skipped | no | `number` | default: 0; minimum: 0 |
| scope | no | `"user" \| "workspace"` | default: "user" |
| workspace_id | no | `(string \| null)` | default: null |
| usage | no | `Schemas["Usage"]` |  |
| diagnostics | no | `Array<Schemas["Diagnostic"]>` |  |

## ProviderTestJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"provider_test"` |  |
| provider_id | yes | `Schemas["Id"]` |  |
| test_kind | yes | `"chat" \| "embedding"` |  |
| valid | yes | `boolean` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |
| usage | yes | `Schemas["Usage"]` |  |

## ModelDiscoveryJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"model_discovery"` |  |
| provider_id | yes | `Schemas["Id"]` |  |
| models | yes | `Array<Schemas["DiscoveredModel"]>` |  |
| diagnostics | yes | `Array<Schemas["Diagnostic"]>` |  |

## WorkflowConversionJobResult

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"workflow_conversion"` |  |
| draft | yes | `Schemas["WorkflowConversionResult"]` |  |
| usage | no | `Schemas["Usage"]` |  |

## SessionTitleJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | no | `"session_title"` | default: "session_title" |
| session_id | yes | `string` | minLength: 1 |
| title | yes | `string` |  |
| applied | no | `boolean` | default: false |
| usage | no | `Schemas["Usage"]` |  |

## JobResult

Type: `(Schemas["ApprovalContinuationJobResult"] \| Schemas["HyperCoordinationJobResult"] \| Schemas["HyperConversationJobResult"] \| Schemas["HyperReviewJobResult"] \| Schemas["HyperExperienceJobResult"] \| Schemas["SessionTitleJobResult"] \| Schemas["McpConnectionJobResult"] \| Schemas["WorkspaceImportJobResult"] \| Schemas["WorkspaceRegistrationJobResult"] \| Schemas["WorkspaceExportJobResult"] \| Schemas["ForkJobResult"] \| Schemas["ExportJobResult"] \| Schemas["ShareJobResult"] \| Schemas["InstallationJobResult"] \| Schemas["GitJobResult"] \| Schemas["MemoryExtractionJobResult"] \| Schemas["IndexRebuildJobResult"] \| Schemas["ProviderTestJobResult"] \| Schemas["ModelDiscoveryJobResult"] \| Schemas["WorkflowConversionJobResult"] \| Schemas["WorkingCopyJobResult"] \| Schemas["ChangeSetJobResult"] \| Schemas["SessionDeleteJobResult"])`.

## RunQuestion

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Opaque resource identifier.; minLength: 1 |
| version | yes | `number` | minimum: 1 |
| created_at | yes | `string` | format: "date-time" |
| updated_at | yes | `string` | format: "date-time" |
| run_id | yes | `Schemas["Id"]` |  |
| generation | yes | `number` | minimum: 1 |
| status | yes | `"pending" \| "answer_received" \| "answered" \| "superseded" \| "cancelled"` |  |
| prompt | yes | `string` |  |
| input_schema | yes | `Schemas["JsonSchemaDocument"]` |  |
| reason | yes | `string` |  |
| input_id | no | `(Schemas["Id"] \| null)` |  |

## RunQuestionPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["RunQuestion"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## RunInputPage

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["RunInput"]>` |  |
| next_cursor | yes | `(Schemas["Cursor"] \| null)` |  |
| snapshot_cursor | yes | `Schemas["Cursor"]` |  |

## JobResume

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_version | yes | `number` | minimum: 1 |

## ExportSettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| max_bytes | no | `number` | default: 67108864; minimum: 1 |
| gist_file_bytes | no | `number` | default: 1048576; minimum: 1 |
| gist_total_bytes | no | `number` | default: 5242880; minimum: 1 |
| gist_max_files | no | `number` | default: 20; minimum: 1 |
| preview_ttl_seconds | no | `number` | default: 1800; minimum: 1 |

## ContextSettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| automatic_compression | no | `boolean` | default: true |
| summary_model_ref | no | `(string \| null)` | default: null |
| tool_preview_chars | no | `number` | default: 2000; minimum: 1 |
| preview_ttl_seconds | no | `number` | default: 1800; minimum: 1 |

## ContextSource

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `Schemas["Id"]` |  |
| version | yes | `number` | minimum: 1 |
| digest | yes | `Schemas["Digest"]` |  |

## WorkingCopySettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| max_file_bytes | no | `number` | default: 67108864; minimum: 1 |
| max_files | no | `number` | default: 100000; minimum: 1 |
| max_total_bytes | no | `number` | default: 2147483648; minimum: 1 |
| prepare_timeout_seconds | no | `number` | default: 300; minimum: 1 |
| capture_attempts | no | `number` | default: 3; minimum: 1 |
| max_diff_bytes | no | `number` | default: 1048576; minimum: 1 |
| max_diff_lines | no | `number` | default: 10000; minimum: 1 |
| exclude | no | `Array<string>` |  |
| include | no | `Array<string>` |  |

## WorkingCopyJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | no | `"working_copy"` | default: "working_copy" |
| working_copy_id | yes | `string` | minLength: 1 |
| snapshot_id | yes | `string` | minLength: 1 |
| root_path | yes | `string` | minLength: 1 |

## FileState

Additional properties: false. Conditional definitions: allOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"file" \| "directory"` |  |
| digest | no | `(string \| null)` | default: null |
| byte_length | no | `(number \| null)` | default: null |
| executable | no | `(boolean \| null)` | default: null |

## ChangeSetJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"changeset"` | default: "changeset" |
| changeset_id | yes | `string` | minLength: 1 |

## VerificationSettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| enabled | no | `boolean` | default: true |
| automatic | no | `boolean` | default: true |
| max_repairs | no | `number` | default: 3; minimum: 0; maximum: 3 |
| checks | no | `Array<Schemas["VerificationCheck"]>` | maxItems: 32 |

## VerificationCheck

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| outcome_requirements | no | `Array<Schemas["OutcomeRequirement"]>` | maxItems: 40 |
| coverage_requirements | no | `Array<Schemas["CoverageRequirement"]>` | maxItems: 12 |
| name | yes | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| executor | no | `"command" \| "worker"` | default: "worker" |
| template_ref | no | `(string \| null)` | default: null |
| command | no | `(Schemas["CommandInput"] \| null)` | default: null |
| stage | yes | `"test" \| "review" \| "lint"` |  |
| instructions | yes | `string` | minLength: 1; maxLength: 32768 |
| paths | no | `Array<string>` | maxItems: 256 |
| requires_process | no | `boolean` | default: false |
| required | no | `boolean` | default: true |
| enabled | no | `boolean` | default: true |

## CoverageRequirement

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `"input_types" \| "entity_identity" \| "relationship_integrity" \| "accepted_transition" \| "failure_recovery" \| "saved_backup_recovery" \| "independent_composition"` |  |
| requirement | yes | `string` | minLength: 1; maxLength: 2048 |
| browser_required | no | `boolean` | default: false |
| inspection_allowed | no | `boolean` | default: false |

## BehaviorScenario

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| given | yes | `string` | Concrete input and prior state, including boundary values.; minLength: 1; maxLength: 2048 |
| when | yes | `string` | Actual entry point and ordered downstream actions exercised.; minLength: 1; maxLength: 2048 |
| then | yes | `string` | Expected observable result, derived from the requirement.; minLength: 1; maxLength: 2048 |
| observed | yes | `string` | Actual values and outcome from the cited execution.; minLength: 1; maxLength: 2048 |
| oracle | yes | `string` | Why the expected result follows from the public contract or business invariant; do not derive the expected value by calling the implementation being checked.; minLength: 1; maxLength: 2048 |
| assertions | yes | `Array<Schemas["AssertionReference"]>` | minItems: 1; maxItems: 32 |

## AssertionReference

Additional properties: false. Conditional definitions: anyOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| process_id | yes | `string` | minLength: 1; maxLength: 256 |
| browser_step | no | `(number \| null)` | Zero-based index in the recorded run_browser calls array, pointing to an actual browser_verify_* assertion, not evaluate, snapshot or screenshot. Reuse a valid existing step; a new execution is not required just to label old evidence.; default: null |
| test_path | no | `(string \| null)` | For a command receipt, the executed test source within its input snapshot.; default: null |
| test_name | no | `(string \| null)` | Exact test or assertion name in that source; inspect actual execution output to confirm it ran. A command exit code alone does not establish this assertion.; default: null |

## AcceptanceEvidence

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| coverage_id | no | `("input_types" \| "entity_identity" \| "relationship_integrity" \| "accepted_transition" \| "failure_recovery" \| "saved_backup_recovery" \| "independent_composition" \| null)` | default: null |
| scenario | no | `(Schemas["BehaviorScenario"] \| null)` | default: null |
| evidence_kind | no | `"execution" \| "inspection"` | Use inspection only for source/documentation observations. Required behavioral outcomes need execution. An explicitly permitted inapplicable coverage dimension needs concrete inspected source paths and an explanation, never a nominal passing test.; default: "execution" |
| criterion_id | no | `(string \| null)` | Copy the service-issued Goal criterion identity and preserve its original requirement.; default: null |
| failure_origin | no | `("product" \| "test_harness" \| null)` | For a failed item only: product means required behavior is defective; test_harness means observed fixture, selector or probe code is wrong and has not established a product defect. Explain the concrete diagnosis in evidence. Unknown origins retain conservative source-repair routing. This never grants a pass or waives the requirement; corrected evidence must still be independently assessed.; default: null |
| obligation_id | no | `(string \| null)` | Copy the service-supplied regression obligation ID when accounting for an existing test change. Explain removed/disabled behavior and the current replacement assertions in evidence; cite their test paths and matching executed receipts.; default: null |
| requirement | yes | `string` | minLength: 1; maxLength: 2048 |
| status | yes | `"passed" \| "failed" \| "blocked"` |  |
| evidence | yes | `string` | minLength: 1; maxLength: 4096 |
| dependency_paths | yes | `Array<string>` | maxItems: 256 |
| process_ids | no | `Array<string>` | maxItems: 64 |

## VerificationReport

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| user_answer | no | `(string \| null)` | A brief natural answer for the user, in their conversational language. Explain this assignment's result and concrete remaining limitation in a few sentences; do not claim overall delivery. Keep machine identifiers, receipt inventories and detailed findings in the other report fields. This answer is presentation, never acceptance evidence.; default: null |
| status | yes | `"passed" \| "failed" \| "blocked" \| "skipped"` |  |
| summary | yes | `string` | Concise coordinator verdict and material coverage limits, separate from user_answer. Put requirement-specific evidence in acceptance_items and actionable defects in findings; do not repeat their full inventories, logs or source text here.; minLength: 1; maxLength: 32768 |
| findings | yes | `Array<string>` | Actionable gaps in required outcomes, with concrete evidence and affected paths. Keep completed coverage in acceptance_items and non-blocking limitations in summary, not in this repair list. Do not invent a defect to populate findings.; maxItems: 64 |
| affected_paths | yes | `Array<string>` | maxItems: 256 |
| dependency_paths | yes | `Array<string>` | maxItems: 1024 |
| process_ids | yes | `Array<string>` | Managed process receipts supporting this verdict. For passed, cite only successful completed checks. Explain superseded harness failures in summary, not as passing evidence. Never omit an unresolved relevant failure to claim success.; maxItems: 256 |
| acceptance_items | no | `Array<Schemas["AcceptanceEvidence"]>` | Evidence for distinct required outcomes. Keep each item's actual dependencies and cited process IDs so unaffected evidence can be reused after a focused repair. Describe each requirement's evidence once, without duplicating the full summary. This refines one report and does not request additional agents or test layers.; maxItems: 64 |

## ForkSettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| preview_ttl_seconds | no | `number` | default: 1800; minimum: 1 |
| max_preview_messages | no | `number` | default: 10000; minimum: 1 |
| max_preview_bytes | no | `number` | default: 16777216; minimum: 1 |
| max_tree_sessions | no | `number` | default: 1000; minimum: 1 |

## FileBoundary

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| snapshot_id | yes | `string` | minLength: 1 |
| message_id | yes | `(string \| null)` |  |
| message_version | yes | `(number \| null)` |  |
| message_ordinal | yes | `number` | minimum: 0 |
| at_requested_message | yes | `boolean` |  |
| digest | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| captured_at | yes | `string` | format: "date-time" |
| kind | yes | `"worktree" \| "snapshot"` |  |
| head | yes | `(string \| null)` |  |
| manifest_artifact_id | yes | `(string \| null)` |  |
| content_url | yes | `(string \| null)` |  |

## WorkflowNodeEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workflow_version_id | yes | `Schemas["Id"]` |  |
| graph_path | yes | `Array<string>` |  |
| node_id | yes | `string` | minLength: 1 |
| native_task_id | yes | `string` | minLength: 1 |
| stage | yes | `"execute" \| "complete"` |  |
| status | yes | `"started" \| "completed" \| "waiting" \| "failed" \| "cancelled"` |  |

## WorkflowNodeEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `Schemas["Id"]` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `number` | minimum: 1 |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"workflow.node"` |  |
| payload | yes | `Schemas["WorkflowNodeEventPayload"]` |  |

## InstallationSettings

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| max_files | no | `number` | default: 10000; minimum: 1 |
| max_file_bytes | no | `number` | default: 8388608; minimum: 1 |
| max_package_bytes | no | `number` | default: 67108864; minimum: 1 |
| max_archive_bytes | no | `number` | default: 67108864; minimum: 1 |
| source_timeout_seconds | no | `number` | default: 120; minimum: 1 |
| install_timeout_seconds | no | `number` | default: 600; minimum: 1 |
| plan_ttl_seconds | no | `number` | default: 1800; minimum: 1 |

## AbsoOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| fast_model | yes | `string` | minLength: 1 |
| slow_model | yes | `string` | minLength: 1 |

## VertexOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| project | yes | `string` | pattern: "^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$" |
| location | yes | `string` | pattern: "^[a-z0-9][a-z0-9-]{0,62}$" |
| api_version | no | `"v1" \| "v1beta1"` | default: "v1" |

## BedrockOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| region | yes | `string` | pattern: "^[a-z]{2}(?:-[a-z0-9]+)+-\\d+$" |
| base_model_id | no | `(string \| null)` | Optional known foundation model for opaque inference profile IDs; no lookup is performed.; default: null |

## WatsonxOptions

Additional properties: false. Conditional definitions: oneOf.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| api_version | yes | `string` | pattern: "^\\d{4}-\\d{2}-\\d{2}$" |
| project_id | no | `(string \| null)` | default: null |
| space_id | no | `(string \| null)` | default: null |
| mode | no | `"foundation" \| "deployment"` | default: "foundation" |
| auth_mode | no | `"iam_api_key" \| "bearer"` | default: "iam_api_key" |
| iam_url | no | `string` | default: "https://iam.cloud.ibm.com/identity/token" |

## OCIOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| compartment_id | yes | `string` | minLength: 1 |
| dialect | no | `"generic" \| "cohere" \| "google" \| "openai" \| "meta"` | default: "generic" |
| auth_mode | no | `"api_key" \| "security_token" \| "profile"` | default: "api_key" |
| config_file | no | `(string \| null)` | default: null |
| profile | no | `string` | default: "DEFAULT"; minLength: 1 |

## KalibrOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| goal | yes | `string` | minLength: 1 |
| tenant_id | yes | `string` | minLength: 1 |
| paths | yes | `{ [key: string]: string }` |  |

## SpendGuardOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| model_ref | yes | `string` | minLength: 1 |
| tenant_id | yes | `string` | minLength: 1 |
| socket_path | yes | `string` | minLength: 1 |
| budget_id | yes | `string` | minLength: 1 |
| window_instance_id | yes | `string` | minLength: 1 |
| unit | yes | `{ [key: string]: Schemas["JsonValue"] }` |  |
| pricing | yes | `{ [key: string]: Schemas["JsonValue"] }` |  |
| claim_amount_atomic | yes | `string` | pattern: "^[1-9][0-9]{0,29}$" |

## CloudIdentityOptions

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| mode | yes | `"azure_cli" \| "azure_client_secret" \| "azure_managed_identity" \| "google_adc" \| "google_service_account" \| "aws_profile" \| "aws_keys" \| "databricks_profile" \| "databricks_oauth"` |  |
| sdk_runtime_ref | no | `(string \| null)` | default: null |
| tenant_id | no | `(string \| null)` | default: null |
| client_id | no | `(string \| null)` | default: null |
| profile | no | `(string \| null)` | default: null |
| config_path | no | `(string \| null)` | default: null |
| credentials_path | no | `(string \| null)` | default: null |
| scope | no | `(string \| null)` | default: null |
| authority | no | `(string \| null)` | default: null |

## SessionDeleteJobResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | no | `"session_delete"` | default: "session_delete" |
| session_id | yes | `string` | minLength: 1 |
| deleted_messages | no | `number` | default: 0; minimum: 0 |
| retained_shared_messages | no | `number` | default: 0; minimum: 0 |
| deleted_artifacts | no | `number` | default: 0; minimum: 0 |
| deleted_snapshots | no | `number` | default: 0; minimum: 0 |
| deleted_blobs | no | `number` | default: 0; minimum: 0 |
| deleted_working_copies | no | `number` | default: 0; minimum: 0 |

## HarnessPolicy

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| version | no | `1 \| 2` | default: 1 |
| mode | yes | `"standard" \| "sim"` |  |
| source | yes | `"draft" \| "workspace" \| "user" \| "default"` |  |
| disabled | no | `Array<"sim_harness" \| "compact_prompts" \| "dynamic_tools" \| "working_context" \| "resource_feedback" \| "automatic_evidence_binding" \| "simplified_execution">` | default: [] |

## Development

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| harness | no | `(Schemas["HarnessPolicy"] \| null)` | default: null |
| id | yes | `string` |  |
| session_id | yes | `string` |  |
| goal | yes | `string` | maxLength: 32768 |
| acceptance_criteria | no | `Array<string>` |  |
| status | no | `"open" \| "active" \| "waiting" \| "paused" \| "completed" \| "cancelled" \| "recovery_required"` | default: "open" |
| revision | no | `number` | default: 1 |
| execution_epoch | no | `number` | default: 0 |
| active_run_id | no | `(string \| null)` | default: null |
| created_at | yes | `string` |  |
| updated_at | yes | `string` |  |
| completed_at | no | `(string \| null)` | default: null |
| baseline_refresh_required | no | `boolean` | default: false |
| module_pipeline | no | `(Schemas["ModulePipelineState"] \| null)` | default: null |
| automatic_repair_limit | no | `(number \| null)` | default: null |
| automatic_repair_receipts | no | `Array<string>` | maxItems: 3 |
| verification_policy | no | `(Schemas["VerificationPolicy"] \| null)` | default: null |

## VerificationPolicy

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| format | no | `"zeek.verification-policy/1"` | default: "zeek.verification-policy/1" |
| strategy | no | `"standard" \| "goal"` | default: "standard" |
| revision | no | `number` | default: 1; minimum: 1 |
| source_id | no | `(string \| null)` | default: null |

## VerificationPolicyTarget

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| development_id | yes | `string` | minLength: 1 |
| expected_revision | yes | `number` | minimum: 0 |

## DevelopmentPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Development"]>` |  |

## DevelopmentAbandon

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|

## AgentTask

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| development_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` |  |
| logical_key | yes | `string` |  |
| managed_by | no | `"coordinator" \| "verification"` | default: "coordinator" |
| contract | yes | `Schemas["AgentTaskContract"]` |  |
| admission_digest | no | `(string \| null)` | default: null |
| execution_binding | no | `({ [key: string]: unknown } \| null)` | default: null |
| command_check | no | `({ [key: string]: unknown } \| null)` | default: null |
| status | no | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` | default: "queued" |
| revision | no | `number` | default: 1 |
| execution_epoch | no | `number` | default: 0 |
| baseline_snapshot_id | no | `(string \| null)` | default: null |
| invocation_id | no | `(string \| null)` | default: null |
| message | no | `string` | default: "" |
| result | no | `{ [key: string]: unknown }` |  |
| module_inputs | no | `{ [key: string]: unknown }` |  |
| verification_strategy | no | `("standard" \| "goal" \| null)` | Service-frozen verification depth at admission; not task-granted authority.; default: null |

## AgentTaskCancel

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_revision | yes | `number` | minimum: 1 |
| expected_generation | yes | `number` | minimum: 1 |

## AgentTaskContract

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| title | yes | `string` | minLength: 1; maxLength: 160 |
| purpose | yes | `"analysis" \| "implementation" \| "verification"` |  |
| template_ref | no | `(string \| null)` | default: null |
| requested_capabilities | no | `(Array<"file_read" \| "file_edit" \| "validation" \| "web_read" \| "artifact_read" \| "skill_read"> \| null)` | default: null |
| task | yes | `string` | minLength: 1; maxLength: 32768 |
| context | no | `string` | default: ""; maxLength: 32768 |
| acceptance_criteria | yes | `Array<string>` | minItems: 1; maxItems: 64 |
| non_goals | no | `Array<string>` | maxItems: 64 |
| writable_paths | no | `Array<string>` | maxItems: 256 |
| owner_key | no | `(string \| null)` | default: null |
| depends_on | no | `Array<string>` | maxItems: 64 |
| input_artifact_ids | no | `Array<string>` | Explicit immutable artifact inputs admitted from the parent scope. An ID in prose grants no access.; maxItems: 4096 |
| images | no | `Array<Schemas["InputImageBlock"]>` | maxItems: 16 |
| role_brief | no | `string` | Task guidance only. It cannot grant authority or change policy.; default: ""; maxLength: 4096 |
| read_paths | no | `(Array<Schemas["FileScopeTarget"]> \| null)` | Restrict the fixed input view. Omit to inherit it; [] grants no file reads.; default: null |

## AgentTaskMessage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| task_id | yes | `string` |  |
| sequence | yes | `number` |  |
| sender | yes | `"user" \| "coordinator"` |  |
| kind | yes | `"clarification" \| "context" \| "guidance"` |  |
| content | yes | `string` |  |
| created_at | yes | `string` |  |
| delivered | no | `boolean` | default: false |

## AgentTaskMessageCreate

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| expected_revision | yes | `number` | minimum: 1 |
| expected_generation | yes | `number` | minimum: 1 |
| client_message_id | yes | `string` | minLength: 1; maxLength: 200 |
| kind | no | `"clarification" \| "context" \| "guidance"` | default: "context" |
| content | yes | `string` | minLength: 1; maxLength: 32768 |

## AgentTaskMessagePage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["AgentTaskMessage"]>` |  |
| cursor | no | `number` | default: 0 |
| next_cursor | no | `(number \| null)` | default: null |

## AgentTaskPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["AgentTaskSummary"]>` |  |

## AgentTaskSummary

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` |  |
| development_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` |  |
| logical_key | yes | `string` |  |
| managed_by | no | `"coordinator" \| "verification"` | default: "coordinator" |
| contract | yes | `Schemas["AgentTaskContract"]` |  |
| admission_digest | no | `(string \| null)` | default: null |
| execution_binding | no | `({ [key: string]: unknown } \| null)` | default: null |
| command_check | no | `({ [key: string]: unknown } \| null)` | default: null |
| status | no | `"queued" \| "running" \| "blocked" \| "succeeded" \| "accepted" \| "failed" \| "cancelling" \| "cancelled" \| "unknown"` | default: "queued" |
| revision | no | `number` | default: 1 |
| execution_epoch | no | `number` | default: 0 |
| baseline_snapshot_id | no | `(string \| null)` | default: null |
| invocation_id | no | `(string \| null)` | default: null |
| message | no | `string` | default: "" |
| result | no | `{ [key: string]: unknown }` |  |
| module_inputs | no | `{ [key: string]: unknown }` |  |
| pending_message_count | no | `number` | default: 0 |
| message_cursor | no | `number` | default: 0 |
| verification_strategy | no | `("standard" \| "goal" \| null)` | Service-frozen verification depth at admission; not task-granted authority.; default: null |

## SessionContextWindow

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| session_id | yes | `string` |  |
| run_id | no | `(string \| null)` | default: null |
| context_epoch | yes | `number` | minimum: 0 |
| context_version | yes | `number` | minimum: 0 |
| status | yes | `"ready" \| "unavailable"` |  |
| model_ref | no | `(string \| null)` | default: null |
| estimated_input_tokens | no | `(number \| null)` | default: null |
| conversation_tokens | no | `(number \| null)` | default: null |
| system_tokens | no | `(number \| null)` | default: null |
| tool_tokens | no | `(number \| null)` | default: null |
| context_window_tokens | no | `(number \| null)` | default: null |
| output_reserve_tokens | no | `(number \| null)` | default: null |
| input_capacity_tokens | no | `(number \| null)` | default: null |
| compression_threshold_tokens | no | `(number \| null)` | default: null |
| error_margin_tokens | no | `(number \| null)` | default: null |
| expected_growth_tokens | no | `(number \| null)` | default: null |
| compaction_recommended | no | `boolean` | default: false |
| context_window_kind | no | `"shared" \| "input"` | default: "shared" |
| remaining_tokens | no | `(number \| null)` | default: null |
| automatic_compression | yes | `boolean` |  |
| overhead_observed | no | `boolean` | default: false |
| diagnostics | no | `Array<Schemas["Diagnostic"]>` |  |

## ContextHistoryPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| items | yes | `Array<Schemas["Context"]>` |  |
| next_version | yes | `number` | minimum: 0 |
| has_more | yes | `boolean` |  |

## ModulePlan

A delivery unit; owner_key binds to a persistent task separately from this ID.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | Stable delivery-unit ID referenced by scopes and depends_on.; pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| owner_key | yes | `string` | Stable original file owner; use 'main' for the main agent. Bind a developer with the same start_agent_task.owner_key. Revisions and repairs cannot reassign its files.; pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| objective | yes | `string` | minLength: 1; maxLength: 4096 |
| files | yes | `Array<string>` | Exact workspace-relative files owned by this module, including any tests it creates. Use '/' separators; no '.', directories, globs, absolute paths or .git. Different owners cannot overlap. Declaring files does not grant filesystem permission.; minItems: 1; maxItems: 256 |
| acceptance_criteria | yes | `Array<string>` | minItems: 1; maxItems: 64 |
| depends_on | no | `Array<string>` | Module IDs whose actual accepted output is needed before this module starts. Must be acyclic. Runtime calls or a shared stable interface alone are not serial dependencies.; maxItems: 64 |
| dependency_notes | no | `string` | Required when depends_on is nonempty: explain the prerequisite output and release condition.; default: ""; maxLength: 4096 |
| interface_contract | no | `string` | Concrete shared inputs, outputs and call/data contracts needed for independent work.; default: ""; maxLength: 4096 |
| parallel_notes | yes | `string` | Explain which work can proceed in parallel and what must wait; avoid speculative module splitting.; minLength: 1; maxLength: 4096 |

## ModuleRelationship

Runtime interactions are separate from implementation ordering and may cycle.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| source | yes | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| target | yes | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| kind | yes | `"call" \| "data" \| "shared_state"` |  |
| contract | yes | `string` | minLength: 1; maxLength: 4096 |

## ModuleVerificationScope

One check of a fixed module combination, never proof of its own input closure.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| level | yes | `"module" \| "group" \| "overall"` |  |
| module_ids | yes | `Array<string>` | Checked module IDs: exactly one for module, at least two for group, all modules for required overall checks. Their files and required accepted inputs are included automatically.; minItems: 1; maxItems: 64 |
| requirement_ids | no | `Array<string>` | Explicit keys from plan.requirements verified by this check. Every requirement must appear on at least one enabled, required check; instructions alone do not establish coverage.; maxItems: 64 |
| relationship_ids | no | `Array<string>` | Explicit plan.relationships IDs tested together. Every relationship needs an enabled, required group or overall check containing both endpoint modules.; maxItems: 64 |
| input_paths | no | `Array<string>` | Additional exact workspace-relative files needed by this check. module_ids already includes module files; omit or use [] if no extra files are needed. Unlike run_shell.input_paths, '.' is forbidden, as are directories and globs. Use '/' separators. Other modules' files require accepted deliveries and may add serial prerequisites; unowned test/config files must be available in the permitted frozen view. Never grants access.; maxItems: 1024 |
| check | yes | `Schemas["VerificationCheck"]` |  |

## ModulePipelinePlan

An approved plan proposes ownership; it never grants filesystem permissions.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| design_summary | yes | `string` | minLength: 1; maxLength: 4096 |
| requirements | yes | `{ [key: string]: unknown }` | Stable requirement IDs mapped to observable acceptance criteria. Link every ID explicitly through scopes.requirement_ids on enabled, required checks. |
| modules | yes | `Array<Schemas["ModulePlan"]>` | minItems: 1; maxItems: 64 |
| relationships | no | `Array<Schemas["ModuleRelationship"]>` | Runtime call/data/shared-state contracts, separate from development ordering. Link each ID through scopes.relationship_ids on a required group or overall check.; maxItems: 128 |
| scopes | no | `Array<Schemas["ModuleVerificationScope"]>` | Declare only the checks needed for the actual change. Coverage may be admitted incrementally; missing module, requirement and relationship coverage stays pending and blocks final acceptance. Enabled, required checks can cover multiple modules; no fixed combination of local, group and overall checks is mandatory. Relationship coverage requires a group or overall check with both endpoints.; maxItems: 128 |
| non_goals | no | `Array<string>` | maxItems: 64 |

## ModuleDelivery

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| module_id | yes | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| version | yes | `number` | minimum: 1 |
| snapshot | yes | `{ [key: string]: unknown }` |  |
| dependency_versions | no | `{ [key: string]: unknown }` |  |
| status | no | `"delivered" \| "accepted" \| "stale"` | default: "delivered" |
| summary | yes | `string` | minLength: 1; maxLength: 32768 |
| publication_key | yes | `string` | minLength: 1; maxLength: 512 |
| owner_epoch | no | `(number \| null)` |  |

## ModuleCheckRecord

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| scope_id | yes | `string` | pattern: "^[a-zA-Z0-9_-]{1,64}$" |
| fingerprint | yes | `string` | minLength: 1; maxLength: 512 |
| snapshot | yes | `{ [key: string]: unknown }` |  |
| module_versions | yes | `{ [key: string]: unknown }` |  |
| status | no | `"queued" \| "passed" \| "failed" \| "blocked" \| "stale"` | default: "queued" |
| task_id | no | `(string \| null)` |  |
| observed_task_revision | no | `number` | default: 0; minimum: 0 |
| run_id | yes | `string` | minLength: 1; maxLength: 512 |
| report | no | `(Schemas["VerificationReport"] \| null)` |  |
| receipts | no | `Array<{ [key: string]: unknown }>` | maxItems: 256 |
| attempts | no | `number` | default: 0; minimum: 0 |
| recovery_context_digest | no | `(string \| null)` |  |
| retained_process_ids | no | `Array<string>` | maxItems: 256 |
| policy_blocked | no | `boolean` | default: false |

## ModuleRepairBatch

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| id | yes | `string` | minLength: 1; maxLength: 512 |
| module_ids | yes | `Array<string>` | minItems: 1; maxItems: 64 |
| scope_ids | yes | `Array<string>` | minItems: 1; maxItems: 128 |
| feedback | yes | `string` | minLength: 1; maxLength: 32768 |
| dispatched | no | `Array<string>` | maxItems: 64 |
| fingerprint | yes | `string` | minLength: 1; maxLength: 512 |
| issue_fingerprint | no | `(string \| null)` |  |
| check_fingerprints | no | `{ [key: string]: unknown }` |  |
| remaining_criteria | no | `(Array<string> \| null)` | default: null |
| strategy_adjustment | no | `boolean` | default: false |

## ModulePipelineState

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| plan | yes | `Schemas["ModulePipelinePlan"]` |  |
| revision | no | `number` | default: 1; minimum: 1 |
| baseline_snapshot | yes | `{ [key: string]: unknown }` |  |
| owners | no | `{ [key: string]: unknown }` |  |
| deliveries | no | `{ [key: string]: unknown }` |  |
| publication_receipts | no | `{ [key: string]: Schemas["ModuleDelivery"] }` |  |
| checks | no | `{ [key: string]: unknown }` |  |
| repair_limit | no | `(number \| null)` | default: 3 |
| repair_batches | no | `Array<Schemas["ModuleRepairBatch"]>` |  |
| repair_requests | no | `{ [key: string]: string }` |  |

## DelegationPolicy

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| enabled | no | `boolean` | default: false |
| template_refs | no | `Array<string>` | maxItems: 64 |

## CommandInput

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| input_paths | no | `Array<string>` | Required workspace-relative files or directories in the command snapshot. Use '.' for integrated checks. This declares dependencies, never extra permissions.; maxItems: 256 |
| command | no | `(string \| null)` | default: null |
| program | no | `(string \| null)` | default: null |
| argv | no | `Array<string>` | maxItems: 256 |
| cwd | no | `string` | default: "."; minLength: 1; maxLength: 4096 |
| shell | no | `"default" \| "powershell" \| "cmd" \| "bash" \| "sh"` | default: "default" |
| timeout_seconds | no | `(number \| null)` | default: null |

## FileScopeTarget

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"file" \| "subtree"` |  |
| path | yes | `string` |  |

## FileScopeAllow

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| kind | yes | `"file" \| "subtree"` |  |
| path | yes | `string` |  |
| operations | yes | `Array<"create" \| "write" \| "delete">` | minItems: 1; maxItems: 3 |

## AgentWriteScope

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| allow | yes | `Array<Schemas["FileScopeAllow"]>` | maxItems: 256 |
| deny | yes | `Array<Schemas["FileScopeTarget"]>` | maxItems: 256 |

## ChangeTextPage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| document_id | yes | `string` |  |
| view | yes | `"diff" \| "full" \| "before" \| "after"` |  |
| offset | yes | `number` | minimum: 0 |
| total_rows | yes | `number` | minimum: 0 |
| page_size | yes | `number` | minimum: 0 |
| rows | yes | `Array<Schemas["ChangeTextRow"]>` |  |
| comparison_status | yes | `"ready" \| "pending" \| "unavailable"` |  |
| change_spans | no | `(Array<Array<number>> \| null)` | Optional first-page change index. Each entry contains the zero-based display offset, removed rows, added rows, removed source lines and added source lines.; default: null |

## ChangeTextRow

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| number | yes | `(number \| null)` |  |
| content | yes | `string` |  |
| kind | yes | `"normal" \| "added" \| "removed" \| "context"` |  |
| continuation | no | `boolean` | default: false |
| no_newline | no | `boolean` | default: false |

## FileChangePreview

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| path | yes | `string` |  |
| page | no | `(Schemas["ChangeTextPage"] \| null)` |  |
| diff | no | `string` | default: "" |
| added_lines | no | `(number \| null)` |  |
| deleted_lines | no | `(number \| null)` |  |
| binary | no | `boolean` | default: false |
| truncated | no | `boolean` | default: false |
| omitted_reason | no | `("binary" \| "size_limit" \| "line_limit" \| "comparison_limit" \| "metadata_only" \| "snapshot_unavailable" \| "intervening_changes" \| "conflict" \| null)` |  |
| before_artifact_id | no | `(string \| null)` |  |
| after_artifact_id | no | `(string \| null)` |  |

## GitChangedFile

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| path | yes | `string` |  |
| area | yes | `"staged" \| "unstaged" \| "untracked" \| "conflicted"` |  |
| status | yes | `string` |  |
| added_lines | no | `(number \| null)` |  |
| deleted_lines | no | `(number \| null)` |  |
| binary | no | `boolean` | default: false |

## RecordedFileChange

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| path | yes | `string` |  |
| kind | yes | `"add" \| "modify" \| "delete"` |  |
| before_hash | no | `(string \| null)` |  |
| after_hash | no | `(string \| null)` |  |
| before_artifact_id | no | `(string \| null)` |  |
| after_artifact_id | no | `(string \| null)` |  |
| continuous | no | `boolean` | default: true |
| added_lines | no | `(number \| null)` |  |
| deleted_lines | no | `(number \| null)` |  |
| line_stats_unavailable | no | `(string \| null)` |  |

## RunChanges

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| run_id | yes | `string` |  |
| session_id | yes | `string` |  |
| status | yes | `"queued" \| "running" \| "waiting_approval" \| "waiting_input" \| "paused" \| "cancelling" \| "cancelled" \| "failed" \| "succeeded" \| "recovery_required"` |  |
| revision | yes | `string` | pattern: "^sha256:[a-f0-9]{64}$" |
| files | yes | `Array<Schemas["RecordedFileChange"]>` |  |
| total | yes | `number` | minimum: 0 |
| next_offset | no | `(number \| null)` |  |
| unknown_operations | no | `number` | default: 0; minimum: 0 |
| active_operations | no | `number` | default: 0; minimum: 0 |

## WorkspacePreview

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| path | yes | `string` |  |
| kind | yes | `"directory" \| "text" \| "image" \| "binary"` |  |
| entries | no | `Array<Schemas["WorkspacePreviewEntry"]>` |  |
| next_offset | no | `(number \| null)` |  |
| text | no | `(string \| null)` |  |
| page | no | `(Schemas["ChangeTextPage"] \| null)` |  |
| media_type | no | `(string \| null)` |  |
| content_base64 | no | `(string \| null)` |  |
| byte_length | no | `number` | default: 0 |
| truncated | no | `boolean` | default: false |

## WorkspacePreviewEntry

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| path | yes | `string` |  |
| kind | yes | `"directory" \| "file"` |  |

## WorkspaceGitChanges

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| workspace_id | yes | `string` |  |
| state | yes | `"ready" \| "not_repository"` |  |
| branch | no | `(string \| null)` |  |
| head | no | `(string \| null)` |  |
| revision | no | `(string \| null)` |  |
| files | no | `Array<Schemas["GitChangedFile"]>` |  |
| total | no | `number` | default: 0; minimum: 0 |
| next_offset | no | `(number \| null)` |  |
| checked_at | yes | `string` | format: "date-time" |

## FileChangeEventPayload

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| operation_id | yes | `Schemas["Id"]` |  |
| workspace_id | yes | `(Schemas["Id"] \| null)` |  |
| status | yes | `"succeeded" \| "unknown" \| "failed"` |  |

## FileChangeEvent

Additional properties: true. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| schema_version | yes | `"1.0"` |  |
| event_id | yes | `Schemas["Id"]` |  |
| sequence | yes | `number` | minimum: 1 |
| session_id | yes | `Schemas["Id"]` |  |
| turn_id | yes | `(Schemas["Id"] \| null)` |  |
| run_id | yes | `(Schemas["Id"] \| null)` |  |
| job_id | yes | `(Schemas["Id"] \| null)` |  |
| generation | yes | `(number \| null)` |  |
| invocation_id | yes | `(Schemas["Id"] \| null)` |  |
| attempt_id | yes | `(Schemas["Id"] \| null)` |  |
| timestamp | yes | `string` | format: "date-time" |
| type | yes | `"files.changed"` |  |
| payload | yes | `Schemas["FileChangeEventPayload"]` |  |

## ProviderScopeTarget

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| write_scope | yes | `Schemas["WriteScope"]` |  |

## ProviderScopeMigration

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| write_scope | yes | `Schemas["WriteScope"]` |  |
| preview_digest | yes | `string` | minLength: 1 |
| copy_credentials | no | `boolean` | default: false |

## ProviderScopePreview

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| provider_id | yes | `string` |  |
| source_scope | yes | `Schemas["WriteScope"]` |  |
| target_scope | yes | `Schemas["WriteScope"]` |  |
| digest | yes | `string` |  |
| credential_copies | no | `Array<string>` |  |
| session_ids | no | `Array<string>` |  |
| configuration_paths | no | `Array<string>` |  |
| blockers | no | `Array<string>` |  |

## ProviderScopeMigrationResult

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| provider | yes | `Schemas["Provider"]` |  |
| previous_provider_id | yes | `string` |  |
| updated_session_ids | no | `Array<string>` |  |
| copied_credential_ids | no | `Array<string>` |  |

## HyperPlanningRange

Half-open character range in an authorized input projection.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| start | yes | `number` | minimum: 0 |
| end | yes | `number` | minimum: 0 |

## HyperPlanningWindowSource

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| input_id | yes | `string` | minLength: 1 |
| input_revision | yes | `number` | minimum: 1 |
| projection_digest | yes | `string` | minLength: 1 |
| read_ranges | no | `Array<Schemas["HyperPlanningRange"]>` |  |
| selected_ranges | no | `Array<Schemas["HyperPlanningRange"]>` |  |

## HyperPlanningWindow

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1 |
| context_epoch | yes | `number` | minimum: 0 |
| sources | yes | `Array<Schemas["HyperPlanningWindowSource"]>` |  |
| latest_sent_in_full | no | `boolean` | default: false |

## HyperContextPassage

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| start | yes | `number` | minimum: 0 |
| end | yes | `number` | minimum: 0 |
| text | yes | `string` |  |

## HyperContextInputPassages

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| input_id | yes | `string` |  |
| input_revision | yes | `number` | minimum: 1 |
| mode | yes | `"full" \| "excerpts"` |  |
| original_differs | no | `boolean` | default: false |
| items | yes | `Array<Schemas["HyperContextPassage"]>` |  |
| next_cursor | no | `string \| null` |  |

## HyperWorkspaceEvidence

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| joint | no | `(Schemas["HyperJointAttempt"] \| null)` | default: null |
| session_id | yes | `string` |  |
| task_id | yes | `string` |  |
| run_id | yes | `string` |  |
| generation | yes | `number` | minimum: 1 |
| snapshot_id | yes | `string` |  |
| snapshot_digest | yes | `string` |  |
| message_id | yes | `string` |  |
| message_version | yes | `number` | minimum: 1 |
| message_digest | yes | `string` |  |
| check | yes | `string` |  |
| summary_digest | no | `(string \| null)` | default: null |
| process_ids | yes | `Array<string>` |  |
| workspace_id | yes | `string` |  |
| workspace_name | yes | `string` |  |

## EventPosition

Last event visible to this read. It cannot authorize an action or resume a stream.

Additional properties: false. Conditional definitions: none.

| Field | Required | Type | Description / constraints |
|---|---|---|---|
| database_epoch | yes | `string` | minLength: 1; maxLength: 256 |
| sequence | yes | `number` | minimum: 0 |

---
status: current
reviewed: 2026-12-29
---

# Execution and context

[简体中文](execution.zh-CN.md) · [Handbook](../README.md)

~~~mermaid
flowchart LR
  A[Freeze mode and scope] --> B[Context]
  B --> C[Developer]
  C -->|Read, change, test or fix| G[Authorized tools]
  G -->|Observed result| C
  C -->|Sim reply| E[Settle effects]
  C -->|Standard when required| D[Verification]
  D -->|Repair| C
  D -->|Verdict| E
  E --> F[Reply with result and limits]
~~~

### Choose how a new task will finish

| Choice | Effect |
| --- | --- |
| Standard execution | Broader tool surface. Development delegation is possible when permitted. |
| Minimal execution, `sim` v3 | A single workspace agent chooses tools, context, tests, repairs and when to reply. No developer children, formal submission, independent reviewer or automatic repair cycle. |
| Ordinary verification in Standard | Evaluate assigned outcomes and applicable risks. |
| Goal | A new task starts in Standard, tracks requirements across rounds and retains independent review. |

HyperAgent coordinates across workspaces. A new dependency or multi-participant handoff requiring shared evidence starts in Standard. Existing tasks keep their frozen mode on follow-up, adoption and recovery. Start a new task to add Goal to a Sim assignment.

With no selected task, the coordinator can propose a new task, answer or clarify. If a provider still proposes a missing current task, the [router](../../core/coordination/native/src/conversation.rs) can resolve a direct order for one named workspace when the authorization quotes its full dispatch instruction, the single proposal names that workspace and there are no dependencies or conflicting targets. The service still checks registration, ownership, permissions and automatic dispatch. A rejected route records a reason on the turn without saving the provider response.

### Execution boundaries

Sim can use an [inline workflow](../../adapters/storage/native/src/workflows/inline.rs) that was enabled for the task and contains no agent node, even in a nested graph. Its approval and tool steps use journal records without a model identity. A restart resumes the same owner and the same pending question. Changing the graph, permissions or pending step invalidates that route. A second developer is still forbidden.

The [Rust cursor](../../core/runtime/src/state.rs) records model turns, pending actions and the reply boundary. The [host](../../apps/server/src/runtime/) binds the completion policy from the frozen task on every open. A checkpoint cannot grant a policy change. Version 1 and 2 tasks retain their previous review rules.

Both paths use the [native journal](../../apps/server/src/runtime/journal.rs). A write-scope decision may require a separate restricted model request by the same agent. It has no action tools. Approvals, isolation, cancellation, current ownership and unknown effects remain host decisions. A final reply waits for background work and reconciliation. Sim records `not_required` and the actual answer, with no verification report or pass. Standard uses the [review decision](../../core/verification/native/src/decision.rs). Imported checkpoints require [offline conversion](../guides/recovery.md).

### How a write limit is applied

[Task scope](../../apps/server/src/tasks/scope.rs) receives only pending user passages and the active limits. A proposal to change them must cite the actual instruction. The host applies the decision at its original revision. A rejected model request, a malformed response and a locally denied proposal lead to distinct failure categories on the scope check. The record carries no model arguments or source text. A failed check still blocks writes. A missing `write_scope` field fails validation even when the correct value would have been an explicit `null`.

| Requested boundary | Effective rule |
| --- | --- |
| Create within this workspace | A sole subtree selector `.` limits operations on already admitted descendants. It cannot address the directory itself. |
| Only change `docs/` | Only matching descendants are candidates. Combining the root selector with a narrower allowance is invalid. |
| Exclude a path or keep a file under another agent's control | Denials, file ownership and every inherited layer still apply. A recursive removal cannot erase a protected child. |

A workspace selector is a restriction on operations, never a filesystem address. It needs a single current input with a verifiable opening directive. An omitted narrower folder, a conflicting prohibition or an uncertain proposal keeps writes on hold. Workflow definitions and historical imports still require ordinary path rules. See the [scope cases](../../tests/compatibility/coordination/routing.test.mjs).

For Chinese instructions, the service checks each clause for the subject of a restriction. A dependency constraint or a limit on successful operations can describe the product. An explicit file, directory, operation or path restriction still takes precedence over a workspace marker. A rejected proposal carries a diagnostic category such as an unmatched quotation or an unverified workspace selector, without the underlying text.

A managed task can be blocked on a current scope question with no files, changes or submitted acceptance items. If execution evidence is required, the service preserves that blocked decision without starting reviewers on an empty workspace. Existing files, submitted evidence and interactive questions follow the normal review and recovery paths.

Answer a scope question with a specific limit or an explicit release such as “Lift the file restriction.” Only evidence from a new user message after the question can resolve it. “Continue” leaves the limit in place. Invalid layer numbers require clarification. An actual revision conflict invalidates the decision.

The [task policy](../../core/delegation/native/src/scope.rs) and the [file guard](../../core/security/native/src/scope.rs) enforce these restrictions together. A selector cannot turn read-only access into write access.

### What the model sees

A request combines the active role, task, allowed capabilities, retained conversation and observations. Minimal mode can expose `read`, `write`, `edit`, `run` and `search_tools`. Availability depends on the workspace and permissions. Managed runs may expose `report_to_coordinator`. Tools such as `manage_context` can be discovered when supported.

A file revision reference resolves only against the current request's verified file result. A stale or ambiguous reference cannot authorize an edit. Large results can be reread from authorized artifacts. Reducing the model view leaves the durable history and evidence intact. Model context capacity and reported usage are separate measurements.

For autonomous minimal tasks, `input_probes` and `execution_feedback` are [optional leads](verification.md). The agent chooses whether to test, repair, rerun or answer. The projection uses only visible, authorized results and spare context. It makes no model call, starts no process and creates no checkpoint or acceptance record. Later edits to the declared input tree can identify affected prior checks.

### Interrupt and resume

A new instruction can change the task revision. Recheck assumptions and keep the receipts of completed effects. On resumption reconcile outstanding operations, then resume from the matching generation and checkpoint. Keep unknown effects pending.

[Checkpoints](../../adapters/storage/native/src/execution/checkpoints.rs) bind the current input and operation positions to the owning run. SQLite readers operate separately from the shared writer. On restart the service checks the active generation and authorization before processing a pending tool. A restored selection keeps the provider's original call and the checked expansion. Changing a method or file invalidates the selection.

[Runtime sources](../../core/runtime/) · [Tool permissions](tools.md) · [Offline migration record](../verification/rust-port.md)

### Tool results and prompt caching

Project inventory and resource hints belong to one request. If the only cache write includes that transient tail, identical tool results earlier in the conversation may have no reusable endpoint after the hint disappears. The [OpenAI prompt caching guide](https://developers.openai.com/api/docs/guides/prompt-caching) describes automatic lookup boundaries and explicit breakpoints.

The [OpenAI adapter](../../adapters/models/native/src/payload/channels.rs) handles the official Responses endpoint for matching GPT-5.6 through 5.9 and GPT-6 family requests without a custom cache policy. When a runtime hint ends the request, the outgoing copy marks the final text of each completed tool batch. Retention, storage settings, tool permissions, message history and checkpoints stay unchanged. Other protocols and compatible endpoints are unaffected. Use provider-reported cached and uncached input by phase. Fewer review requests can lower the overall ratio even when the development prefix stays stable.

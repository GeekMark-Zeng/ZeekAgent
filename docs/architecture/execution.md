---
status: current
reviewed: 2026-12-22
---

# Execution and context

[简体中文](execution.zh-CN.md) · [Handbook](../README.md)

~~~mermaid
flowchart LR
  A[Intent] --> B[Context]
  B --> C[Execute]
  C --> D[Verify]
  D -->|Missing evidence| C
  D -->|Defect| E[Repair]
  E --> D
  D --> F[Reply with result and limits]
~~~

### Choose two independent settings

| Choice | Effect |
| --- | --- |
| Standard execution | Broader tool surface. Development delegation is possible when permitted. |
| Minimal execution, `sim` | One development agent. Compact tool descriptions, local references and model-directed context management. |
| Ordinary verification | Evaluate the assigned outcomes and applicable risks. |
| Goal verification | Track acceptance across iterations and preserve required independent review. |

HyperAgent coordinates across workspaces. Execution mode applies to workspace work. A single developer can still have an independent reviewer. Follow-ups preserve the original task's scope.

### Execution boundaries

The [Rust cursor](../../core/runtime/src/state.rs) records the model turn, pending proposals and delivery boundary. The [execution host](../../apps/server/src/runtime/) checks the lease, reconciles effects and advances it. [Standard and minimal strategies](../../harnesses/) choose from authorized tools and use the [same verifier](../../core/verification/native/). Selecting a tool grants no authority.

Standard execution can schedule authorized specialists. Minimal execution has one developer. The [review decision](../../core/verification/native/src/decision.rs) determines whether to repair, recheck, deliver or preserve unresolved work. Both modes use the [native journal](../../apps/server/src/runtime/journal.rs). Old framework checkpoints must first pass [offline conversion](../guides/recovery.md).

### What the model sees

A request combines the active role, task, allowed capabilities, retained conversation and observations. Minimal mode can expose `read`, `write`, `edit`, `run` and `search_tools`. Availability depends on the workspace and permissions. Managed runs may expose `report_to_coordinator`. Tools such as `manage_context` can be discovered when supported.

A file revision reference resolves only against the current request's verified file result. A stale or ambiguous reference cannot authorize an edit. Large results can be reread from authorized artifacts. Reducing the model view leaves the durable history and evidence intact. Model context capacity and reported usage are separate measurements.

### Interrupt and resume

A new instruction can change the task revision. Recheck assumptions and keep the receipts of completed effects. On resumption reconcile outstanding operations, then resume from the matching generation and checkpoint. Keep unknown effects pending.

[Checkpoints](../../adapters/storage/native/src/execution/checkpoints.rs) bind the current input and operation positions to the owning run. SQLite readers operate separately from the shared writer. On restart the service checks the active generation and authorization before processing a pending tool. A restored selection keeps the provider's original call and the checked expansion. Changing a method or file invalidates the selection.

[Runtime sources](../../core/runtime/) · [Tool permissions](tools.md) · [Offline migration record](../verification/rust-port.md)

### Tool results and prompt caching

Project inventory and resource hints belong to one request. If the only cache write includes that transient tail, identical tool results earlier in the conversation may have no reusable endpoint after the hint disappears. The [OpenAI prompt caching guide](https://developers.openai.com/api/docs/guides/prompt-caching) describes automatic lookup boundaries and explicit breakpoints.

The [OpenAI adapter](../../adapters/models/native/src/payload/channels.rs) handles the official Responses endpoint for matching GPT-5.6 through 5.9 and GPT-6 family requests without a custom cache policy. When a runtime hint ends the request, the outgoing copy marks the final text of each completed tool batch. Retention, storage settings, tool permissions, message history and checkpoints stay unchanged. Other protocols and compatible endpoints are unaffected. Use provider-reported cached and uncached input by phase. Fewer review requests can lower the overall ratio even when the development prefix stays stable.

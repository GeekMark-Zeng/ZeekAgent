---
status: current
reviewed: 2026-12-19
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

The [kernel](../../CoreService/src/modules/agent/internal/kernel/lifecycle.py) owns generation checks, waits, stops and completion. It delegates one step to the [engine adapter](../../CoreService/src/modules/agent/internal/engines/langgraph/). [Standard and minimal strategies](../../CoreService/src/modules/agent/internal/harnesses/) select among already authorized tools. Both use the [same verification entry](../../CoreService/src/modules/agent/internal/verification/assembly.py). Tool selection cannot grant access.

Both modes currently use LangGraph and preserve graph nodes, messages and checkpoint formats. Tool middleware, context and storage still have framework dependencies that any replacement must address.

### What the model sees

A request combines the active role, task, allowed capabilities, retained conversation and observations. Minimal mode can expose `read`, `write`, `edit`, `run` and `search_tools`. Availability depends on the workspace and permissions. Managed runs may expose `report_to_coordinator`. Tools such as `manage_context` can be discovered when supported.

A file revision reference resolves only against the current request's verified file result. A stale or ambiguous reference cannot authorize an edit. Large results can be reread from authorized artifacts. Reducing the model view leaves the durable history and evidence intact. Model context capacity and reported usage are separate measurements.

### Interrupt and resume

A new instruction can change the task revision. Recheck assumptions and keep the receipts of completed effects. On resumption reconcile outstanding operations, then resume from the matching generation and checkpoint. Keep unknown effects pending.

[Runtime sources](../../CoreService/src/modules/agent/internal/) · [Tool permissions](tools.md)

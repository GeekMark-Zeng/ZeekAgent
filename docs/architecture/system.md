---
status: current
reviewed: 2026-12-29
---

# System architecture and reading paths

[简体中文](system.zh-CN.md) · [Handbook](../README.md) · [Repository map](../overview/project-structure.md)

**Studio handles interaction, CoreService executes work and the model proposes the next step.** Follow “Fix duplicate imports and prove the fix survives a restart.” Studio first shows a pending message. The service accepts it and records its execution identity. A proposed write still has to pass permission and version checks.

## Pick a reading path

| Question | Suggested sequence |
| --- | --- |
| Which mode fits my task? | [Comparison and shared loop](execution.md) → [Standard and Goal](standard.md) or [Sim](minimal.md) |
| What reaches the model on each call? | [Prompts and tools](model-input.md) → [Context and summaries](context.md) → [Long-term memory](memory.md) |
| What counts as evidence? | [Tool authority](tools.md) → [Review decisions](verification.md) → [Execution evidence](evidence.md) |
| How do projects work together? | [Coordination and handoff](coordination.md) → [Workspace subtasks](standard.md#delegation-in-practice) |
| How does work survive a disconnect or crash? | [Processes and persistence](core-service-rust.md) → [Event replay](../reference/api/api-events.md) → [Checkpoints](../guides/review.md) |

## From input to a visible result

~~~mermaid
flowchart TD
  R[Studio] <-->|Typed IPC| H[Electron host]
  H <-->|Local HTTP and SSE| A[CoreService]
  A <-->|Queue and lease| T[Rust run host]
  T <--> P[Policy and context]
  T <--> M[Model adapter]
  T --> G[Grants and tools]
  G --> J[(Journal)]
  T <--> J
  J --> V[Review if needed]
  V --> T
~~~

1. **Admit.** The host submits a request through a restricted bridge. The service binds session, workspace, model and mode, then records a turn and run. Queued work still needs to become eligible.
2. **Execute.** The host holding the lease builds each request. The model proposes reads, edits or tests. The service checks authority, performs the action and feeds observations into the next exchange.
3. **Deliver.** A self-directed Sim agent describes which checks it ran. Standard verifies according to the task. Goal requires independent evidence for the restart claim. A real defect can send work back to development.
4. **Rebuild the UI.** The host reads committed snapshots and subscribes to events. Reconnection restores a view. Resuming execution separately checks leases, checkpoints and uncertain effects.

## Distinguish these records in code and logs

| Records | Meaning | When it matters |
| --- | --- | --- |
| Workspace and working copy | Registered project boundary and file view used for execution | Registration succeeded but files are still being prepared |
| Session and turn | Conversation history and one accepted user turn | A session can continue earlier work or start a new task |
| Development and run | Continuing task and one execution | A follow-up can retain the task's settings with a new execution record |
| Invocation and attempt | Acting identity and one model or tool attempt | A single agent can make many calls |
| Generation and `context_epoch` | Execution ownership and context visibility, respectively | Clearing context does not undo file operations |
| Objective and work item | A coordination goal and the part assigned to one workspace | Joint requirements can remain after local completion |

## Where to change behavior

| Concern | Entry point |
| --- | --- |
| Shared types and validation | [Domain](../../core/domain/native/) · [HTTP contracts](../../contracts/api/) |
| Scheduling, execution and review | [Scheduler](../../core/scheduler/) · [Runtime](../../core/runtime/) · [Verification](../../core/verification/native/) |
| Durable effects and reads | [Native storage](../../adapters/storage/native/) · [History](../../adapters/storage/history-rs/) |
| UI and host | [Desktop bridge](../reference/studio-ipc.md) |

Use public interfaces across modules. Run `npm run ci:architecture` from the repository root after dependency changes. It verifies the Rust dependency graph, client imports, contract generation and entry points. See the [native build record](../verification/rust-port.md) before switching profiles.

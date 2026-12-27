---
status: current
reviewed: 2026-12-27
---

# How Studio runs a task

[简体中文](system.zh-CN.md) · [Handbook](../README.md)

~~~mermaid
flowchart TD
  R[React UI] <-->|Typed requests and events| P[Sandboxed preload]
  P <--> H[Electron host]
  H <-->|HTTP and SSE over loopback| S[CoreService]
  S --> M[Configured model provider]
  S --> W[Workspace tools]
  S --> B[Isolated browser]
  S <--> D[(SQLite, checkpoints and artifacts)]
~~~

[CoreService internals and failure handling](core-service-rust.md)

### Follow a message

1. The renderer shows a pending message. The trusted host validates the operation, attaches concurrency headers when required and sends it to the selected service.
2. The service persists the turn, associates it with the session and queues the run. The dispatcher admits work as capacity becomes available.
3. The [runtime](execution.md) selects context and tools. Permission, ownership and input checks precede effects. The host owns browser and file-transfer capabilities.
4. Committed changes produce [events](../reference/api/api-events.md). The client can reconstruct a view after reconnecting. [Verification](verification.md) binds claims to the current inputs.

### Where to change behavior

| Concern | Entry point |
| --- | --- |
| Shared types and validation | [Domain](../../core/domain/native/) · [HTTP contracts](../../contracts/api/) |
| Scheduling, execution and review | [Scheduler](../../core/scheduler/) · [Runtime](../../core/runtime/) · [Verification](../../core/verification/native/) |
| Durable effects and reads | [Native storage](../../adapters/storage/native/) · [History](../../adapters/storage/history-rs/) |
| UI and host | [Desktop bridge](../reference/studio-ipc.md) |

Use public interfaces across modules. Run `npm run ci:architecture` from the repository root after dependency changes. It verifies the Rust dependency graph, client imports, contract generation and entry points. See the [native build record](../verification/rust-port.md) before switching profiles.

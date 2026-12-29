---
status: current
reviewed: 2026-12-29
---

# Inside CoreService

[简体中文](core-service-rust.zh-CN.md) · [Handbook](../README.md)

A request to “edit this file and check the result” crosses four independently testable boundaries. Studio identifies a session. The service freezes the task and its authority. The runtime proposes one transition. A host records the result of each action before the next transition can use it.

~~~mermaid
flowchart TB
  R[Studio renderer] <-->|typed IPC| H[Electron host]
  CLI[Local CLI] --> A
  H <-->|HTTP and SSE| A[Native API]
  A --> S[Application and worker queues]
  S <--> J[(SQLite journal and file references)]
  S --> T[Task host]
  T <--> C[Execution cursor]
  T --> P[Harness and context]
  T --> M[Model adapter]
  T --> B[Authorized tool or browser]
  T --> V[Verification when selected]
  M --> E[Model receipt]
  B --> E
  V --> E
  E --> J
  J -. committed events .-> A
~~~

## Process ownership

| Program | Responsibility | Entry |
| --- | --- | --- |
| Studio | Owns the desktop windows, typed bridge, local service lifetime and browser views | [Desktop](../../apps/desktop/) |
| `zeekagent-supervisor` | Supervises the bundled launch and ties shutdown to the owner | [Supervisor](../../apps/supervisor/) |
| `zeekagent-server` | Composes the HTTP listener, storage, worker pools, run host and browser pairing | [Server entry](../../apps/server/src/main.rs) |
| `zeekagent` | Queries the local service and exposes explicit local maintenance commands | [CLI](../../apps/cli/) |
| `zeekagent-migrate` | Operates on stopped profiles, transfer packages, backups and reviewed cutovers | [Maintenance](../../tooling/migration/native/) |

In a bundled launch the owner selects loopback and an ephemeral port. It checks the readiness record against the launch identity. Browser pairing material travels through a private input channel. Shutdown and owner loss close admission. A standalone development process has an explicit lifetime and [profile selection rules](../guides/core-service.md). A profile has one writer owner. Studio startup never migrates data.

The [API listener](../../adapters/api/native/src/listener.rs) and [HTTP snapshot preview](../../apps/desktop/browser/snapshot-site.ts) share a [port list](../../contracts/api/fetch-blocked-ports.json) based on [Fetch](https://fetch.spec.whatwg.org/#port-blocking). They accept at most eight dynamic assignments before startup fails. Only the accepted listener serves a request. An explicit service port stays fixed. Rejected sockets are released and no business operation is retried.

### How Studio discovers execution support

[Health and capabilities](../../adapters/api/native/src/capabilities.rs) describe this service instance. A service with a dispatcher reports the `agent`, `branch`, `approval`, `mcp_tool` and `subgraph` workflow nodes and the `trusted_local` backend. On Windows the `isolated` container backend also requires an enabled configuration, the local Linux engine and a verified command image pinned by digest. The check does not pull images or start containers. A transport-only server and an inspection service advertise no execution backends. Interactive pseudo-terminals remain unavailable.

The 750 ms probe runs outside the database transaction. For five seconds a matching configuration can reuse the engine result. A positive cache hit still requires a current on-disk configuration digest. If the configured sandbox is unavailable, `getHealth` reports `degraded` and `sandbox_unavailable`. The service remains reachable. A task that needs isolation cannot silently switch to local execution.

Capability discovery cannot grant execution. The workspace, effective permissions, pending decisions and current policy are checked when each action is admitted.

## One user message

1. The [renderer](../../apps/studio/) renders the pending message. The preload exposes the [bridge](../../contracts/ipc/). The trusted host validates the operation and sends its typed request. Repeated writes use the original idempotency key. An edit with a new meaning requires a new key.
2. The [API adapter](../../adapters/api/native/src/) checks the route, request size, loopback authority and browser origin. State-dependent commands carry version or generation preconditions. The service records a turn, run and scheduled work. A successful queue response means admission, not completion.
3. The [scheduler](../../core/scheduler/) tracks capacity and wakeups. [Workers](../../apps/server/src/workers.rs) claim ready work with a lease. Model calls, file snapshots and subprocesses run outside the database write transaction. The host checks the owner again when publishing a result.
4. The [cursor](../../core/runtime/src/state.rs) chooses between `Model`, `Tools`, `AwaitAnswer`, `Review` and `Complete`. The [run host](../../apps/server/src/runtime/) supplies observations and performs I/O. Restoring the cursor requires the matching run, generation and actor.
5. The journal saves action results, checkpoints and user-visible events. The client reads the committed projection and follows updates. After a disconnect, [event positions](../reference/api/api-events.md) allow replay. A stale cursor calls for a fresh snapshot.

## Who makes each decision?

| Question | Owner | Rule |
| --- | --- | --- |
| What should happen next? | [Runtime](../../core/runtime/) and [task strategy](../../harnesses/) | The strategy limits the choices the model can see. |
| What information may this call see? | [Context](../../core/context/native/) and [storage projection](../../adapters/storage/native/src/context/) | Rebuild a working view from authorized sources. Edits to the view leave stored history intact. |
| May an action execute? | [Policy](../../core/security/native/), [tool contracts](../../core/tools/) and the host | Resolve scope, input version, effective permission, approval and isolation against current state. |
| What must be verified? | [Verification](../../core/verification/native/) and [review host](../../apps/server/src/review.rs) | Bind original requirements to the current files, authorized reads and actual executions. |
| Who owns a delegated result? | [Delegation](../../core/delegation/native/) and [coordination](../../core/coordination/native/) | Keep the source instruction, recipient, scope and result revision together. |

### Tracing a decision during a run

[Compare delivery paths](execution.md) for Standard, Goal and Sim. For debugging, inspect [prompts and tools](model-input.md), the [working view](context.md) and [review decisions](verification.md). Cross-workspace work also needs [source ownership and delivery checks](coordination.md).

## Why a ready working copy may still wait

At [startup](../../apps/server/src/workers.rs) the service reconciles effects, jobs and runs before opening workers. Runs, provider jobs, coordination, memory and working-copy preparation have distinct scheduling paths. Finishing a copy satisfies one prerequisite.

| Wait point | What can hold the work | Code to inspect |
| --- | --- | --- |
| Claiming a run | Occupied slots, earlier turns in the session, active work in the same workspace or unsettled processes | [Durable queue](../../adapters/storage/native/src/execution/queue.rs) and `concurrent_runs` |
| Dispatch admission | Managed work also requires automatic dispatch, active objective and item, open workspace intake and room below the ceiling | [Dispatch](../../adapters/storage/native/src/hyper/dispatch.rs) |
| Model request | A claimed run can still wait for a shared model slot | [Workers](../../apps/server/src/workers.rs) and `concurrent_model_requests` |
| Committing state | Queueing, acquiring the write lock and running the transaction each take time | Three intervals in [writer timings](../../adapters/storage/native/src/writer.rs) |

The [scheduler](../../core/scheduler/src/lib.rs) subscribes to changes before claiming up to the free capacity. Several commits can produce one wakeup. Current database state determines eligibility. The worker holds a lease and checks ownership again before committing. Shutdown signals active tasks and drains workers so they can release resources.

The writer uses bounded admission with internal `Control`, `Ready` and `Normal` queues. With other work waiting, four consecutive controls yield an opportunity to other writes. Ready items also yield to waiting normal writes. This order does not promise fixed latency. See the [load measurements](../verification/stability.md).

## Persistence and recovery

~~~mermaid
sequenceDiagram
  participant H as Host
  participant J as Journal
  participant X as External action
  H->>J: Authorize and record intent
  J-->>H: Operation identity and current owner
  H->>X: Execute once
  alt Confirmed outcome
    X-->>H: Observed result
    H->>J: Verify ownership and settle
    J-->>H: Committed progress
  else Outcome unresolved
    H->>J: Preserve the pending operation
    J-->>H: Reconciliation required
  end
~~~

The [bounded writer](../../adapters/storage/native/src/writer.rs) separates time queued, lock acquisition and transaction duration. Control requests have a distinct queue. Read-side projections use separate connections. SQLite WAL permits readers to see a consistent committed state. No request timeout alone proves that an effect was rolled back.

A [checkpoint](../../adapters/storage/native/src/execution/checkpoints.rs) belongs to a session, run, generation and configuration. **Continue** re-enters eligible work after validating its current boundary. **Replay** requires a terminal source, an idle session and a matching [impact preview](../../adapters/storage/native/src/execution/replay/preview.rs). It starts a new execution against current files. Previous approvals and successful reviews do not authorize new effects. A fork has its own conversation boundary. See [review and recovery](../guides/review.md).

### Older profiles

The [history reader](../../adapters/storage/history-rs/) handles the supported historical layouts offline. Export an offline copy, import into a separate directory, inspect the review digest and compare sessions, checkpoints, settings and credential availability. Keep the original profile and its matching executable until the new binding and rollback have been checked. [Recovery commands](../guides/recovery.md).

## Model and tool boundary

[Model types](../../core/models/) describe role, content, tool calls, completion and usage. The [provider adapter](../../adapters/models/native/) chooses the wire protocol, checks capabilities and binds an approved route and credential revision. A discovered model, saved configuration and admitted request are three different states. [Provider settings](../guides/providers-and-models.md) explain the selection order.

A write is checked against its intended path and revision. Commands use the approved executable and frozen inputs. Browser actions use a paired [browser host](../../adapters/browser/native/) and isolated storage. An MCP tool goes through [its own transport](../../adapters/mcp/native/) and the same action boundaries. None of these outputs can change the authority for a later call.

## Change one layer

- To replace a view, retain the typed bridge, event offsets and operation semantics. Run the affected client tests with the real host.
- To change an execution strategy, keep serialization compatibility and test interruption between model, tool, commit and resume. Verify that the same completed effect cannot run twice.
- To add a provider, exercise request encoding, streaming, tool results, cancellation and refusal on loopback before a live test.
- To change a storage layout, use the [offline process](../guides/recovery.md). Verify both the forward route and rollback against independent profiles.

[Repository map](../overview/project-structure.md) · [Interface and behavior checks](../verification/rust-port.md) · [Release checklist](../roadmap/core-service-rust-migration.md)

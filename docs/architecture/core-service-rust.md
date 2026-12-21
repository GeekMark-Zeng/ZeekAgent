---
status: planned
reviewed: 2026-12-21
---

# CoreService 2.0 architecture for a Rust implementation

[简体中文](core-service-rust.zh-CN.md) · [Handbook](../README.md) · [Phases A–I, acceptance and rollback](../roadmap/core-service-rust-migration.md)

**Studio should start, hold conversations, coordinate workspaces, run native tools, handle approvals, verify results and recover on a machine without a Python service environment.** This is a proposal. See [system boundaries](system.md), [execution and context](execution.md) and [data protection and recovery](../guides/recovery.md) for current behavior. The process names, modules and record formats below describe the proposed system.

| Question | Where to look |
| --- | --- |
| What changes and how does Studio stay compatible? | [Scope and deployment](#scope) |
| How does a model call become resumable work? | [Runtime](#runtime) · [Harnesses and context](#harness) |
| How do multiple providers connect and how are tool effects constrained? | [Model integration](#models) · [Permissions and isolation](#security) |
| What happens after power loss during a write? Can an old task resume? | [Storage and recovery](#storage) · [Historical data](#history) |
| Who can declare success? | [HyperAgent coordination](#coordination) · [Formal acceptance](#verification) |

<a id="scope"></a>

## Scope and deployment

### Reference implementation

At `7d9abb9`, `apps/server`, `core`, `harnesses` and `adapters` contain 1,616 Python files and 211,261 lines including comments and blank lines. Execution engines account for 82,096 lines and storage for 63,254. The repository also has about 178,000 lines of Python tests. Measure progress by verified behavior. Line counts describe scale only.

The [HTTP contract](../../contracts/api/openapi/openapi.json) at `1.0.0-rc.188` covers 196 paths, 243 operations and 546 models. The [event contract](../../contracts/events/stored-event.schema.json) defines 42 event types. The database is `current-26`. Use these counts to detect omissions. Track changes to the supported service throughout development and verify the inventory again before cutover.

### Eight design decisions

| ID | Proposal | Consequence |
| --- | --- | --- |
| R01 | Implement CoreService in Rust | The service, CLI, supervisor, database maintenance and model transport run without Python. Authorize project toolchains separately. |
| R02 | Own the Agent Runtime | The kernel controls transitions, scheduling, interruption and identity of external operations. |
| R03 | Remove LangGraph and LangChain from production | Versioned execution state supports recovery. Use legacy frameworks only in an isolated offline conversion step. |
| R04 | Own the model interface and reuse Rust protocol libraries | Libraries are replaceable. The service owns model selection, credentials, networking, continuation and accounting. |
| R05 | Keep SQLite WAL | Order business writes and checkpoint commits together. Use an independent read-only snapshot for long history scans. |
| R06 | Use a modular monolith with isolated processes | Agents are asynchronous tasks by default. Keep process boundaries around user code, third-party tools and browser execution. |
| R07 | Retain React and Electron | Preserve user interactions, HTTP, SSE, IPC and client SDK contracts. Replace the bundled launch chain. |
| R08 | Develop in isolation and switch the complete store after validation | One service owns each data directory. Prohibit dual writes, duplicated paid requests and concurrent changes to a user's project by the two implementations. |

### Processes and trust boundaries

~~~mermaid
flowchart TB
  UI[Studio renderer] --> Bridge[Restricted preload bridge]
  Bridge --> Host[Electron host]
  Host -->|Launch and supervise| Sup[zeekagent-supervisor.exe]
  Sup --> Service[zeekagent-core.exe]
  Host <-->|Loopback HTTP and SSE| Service
  CLI[Rust CLI] -->|Online requests| Service
  subgraph Modules[CoreService internals]
    App[Application services and sessions] --> Coord[HyperAgent]
    App --> Queue[Scheduler]
    Coord --> Queue
    Queue --> Runtime[Kernel and harness]
    Runtime --> Context[Context and memory]
    Runtime --> Models[Model interface]
    Runtime --> Checks[Formal acceptance]
    Runtime --> Tools[Tools and authorization]
    Checks -->|Request checks| Tools
    Runtime --> Store[Transactions and recovery]
    Store --> Events[Committed events]
  end
  Service --> App
  Events --> Service
  Store --> Data[(SQLite and artifacts)]
  Models --> Net[Managed model transport]
  Tools --> Workers[Isolated executors and MCP]
  Tools <-->|Paired protocol| Browser[Electron browser host]
  Maintenance[Offline maintenance CLI] -.->|After shutdown and exclusive access| Data
~~~

- **Desktop.** Retain the sandbox and restricted IPC. The host locates the supervisor under trusted application resources. A one-time handshake verifies the process, version and readiness. Models, project settings and service responses cannot select the launcher. Development, installed and temporary profiles stay separate.
- **Service.** Bind locally over loopback. Check Host, Origin, request size, resource scope and versions. Health and recovery progress are available during startup. Dispatch begins only after reconciliation. Closing Studio must leave a separately started external service running.
- **Execution environments.** The supervisor and executors manage process trees. Python, Node.js, external MCP and other project tools use dedicated environments on demand. A missing interpreter blocks only work that requires it. Locate browser resources independently of `core-runtime/Lib/site-packages`.
- **Shutdown.** Stop dispatch, settle commits already in progress, reconcile workers and release eligible leases and the directory lock. The supervisor may reap only processes it owns. A client disconnect alone does not cancel a run.

### Repository and dependency direction

Use a [Cargo workspace](../roadmap/core-service-rust-migration.md#phase-b) for the Rust implementation. These directories describe responsibilities. Start with approximately 10–16 primary crates, grouping code by dependency direction and how often it changes together.

| Target location | Responsibility |
| --- | --- |
| `apps/{server,cli,supervisor}` | Entry points, lifecycle, dependency assembly and platform startup. |
| `apps/{studio,desktop}`, `packages/` | Existing UI, host, client state, generated SDK, bridge and design system. |
| `core/{domain,ports,kernel}` | Domain identity, invariants, pure transitions and consumer-defined storage and execution interfaces. |
| `core/{application,runtime,scheduler,coordination}` | Use cases, the agent loop, capacity and work order dependencies. |
| `core/{context,memory,models,tools,workflows}` | Model input, durable memory, invocation semantics, tool descriptions and workflow versions. |
| `core/{security,verification,recovery}` | Authorization, evidence decisions and fault reconciliation. |
| `harnesses/{minimal,standard}` | Which capabilities to present and how to organize execution. |
| `adapters/{api,storage,models,filesystem,processes,sandbox,browser,network,credentials,mcp}` | HTTP, SQLite, artifacts, migrations, protocol adapters and controlled system calls. |
| `contracts/`, `resources/` | Retain public contracts, tools, skills, provider records and prompts. Version storage formats independently. |
| `tests/`, `evals/`, `tooling/`, `docs/` | Behavioral comparisons, fault injection, load testing, release tooling and bilingual documentation. |

Application services call the kernel and its ports. Adapters implement those ports. Only entry points assemble dependencies. The domain has no Tokio, HTTP, SQLite or provider SDK dependency. Expose complete transactions as typed operations. Review the [198 files with registered transaction access](../../storage-adapters.json) to prevent cross-module SQL from carrying over to Rust. This rule targets the new service and leaves the old service in place during development.

Evaluate Tokio, Axum, Tower, reqwest, Serde, rusqlite, tracing, thiserror, clap and windows-rs first. Candidates for file watching, syntax analysis and testing include notify, Tree-sitter, proptest, Criterion and Loom. Review versions, licenses, maintenance, platform support and replacement interfaces before locking dependencies.

<a id="runtime"></a>

## Runtime

### Ownership and lifetime

| Identity | Lifetime and invariant |
| --- | --- |
| `Session`, `Turn` | A session holds many turns. Repeating an accepted request returns the same turn. Quoting a message grants no read access. |
| `Objective`, `WorkItem` | A coordination session may have several independent objectives. Each owns its requirements and work orders. An order binds to an objective revision and workspace. |
| `Development`, `Run` | A development can span runs. A run generation distinguishes live execution from superseded work. |
| `Invocation`, `Attempt` | An invocation identifies a developer or reviewer. An attempt identifies an individual call. Retrying model transport cannot create another objective or order. |
| `Operation` | A run or background job owns each external effect. A run also binds its generation. Reconnection grants no new authorization. |
| `Checkpoint`, `Snapshot` | A checkpoint identifies where to continue. A snapshot identifies immutable review inputs. Version them separately. |
| `Evidence`, `Acceptance` | Evidence records observations. Acceptance evaluates requirements against the policy and applicable inputs, retaining earlier verdicts. |

### How a transition works

Given confirmed state and one input event, the kernel computes the next state, domain events and requested effects. Record time, generated identities and external observations as explicit inputs. Identical state and inputs should produce identical decisions. Offline replay compares decisions and requested effects without executing commands or calling models.

~~~mermaid
flowchart TD
  A[Claim and check generation] --> B[Handle controls and new input]
  B --> C[Project context and allowed tools]
  C --> D[Request model]
  D --> E{What arrived?}
  E -->|Tool call| F[Resolve target and evaluate policy]
  F -->|Ask| G[Persist wait state]
  G -->|Recheck after reply| B
  F -->|Deny| B
  F -->|Allow| H[Register operation and recheck before execution]
  H -->|Known outcome| J[Commit receipt and progress]
  J --> B
  H -->|Unknown outcome| K[Reconcile effects]
  E -->|Proposed answer| L[Settle child tasks and effects]
  L --> M{Verify under policy}
  M -->|Missing citations and a check remains| N[One targeted read-only check]
  N -->|New information| M
  N -->|No new information| P
  M -->|Confirmed defect with repairs left| B
  M -->|Passed, failed, unnecessary or still blocked| P[Record answer and acceptance separately]
  E -->|Incomplete or interrupted| K
  K -->|Reconciled outcome| J
  K -->|Unresolved| Q[Preserve recovery point and protected resources]
~~~

1. Reserve capacity. Check status, revision, generation and lease in a short transaction. A losing claimant starts no external work.
2. Read current control requests. Resolve follow-up, pause, cancellation or continuation. Freeze ordinary defaults at admission. Apply tightened permissions at every subsequent execution boundary.
3. Commit the intended operation and state change atomically. Interact with models, tools and people outside transactions. Commit the validated receipt, state and events after the effect. Late results from superseded generations may help reconciliation but cannot overwrite current state.
4. Save recovery positions at model return, tool settlement, waits, review and delivery boundaries. Settle child tasks before publishing an answer. Track execution success separately from formal acceptance.

Preserve [run lifecycle behavior](../../core/ports/api/run_lifecycle.py) and the six phases `context`, `intent`, `execute`, `verify`, `fix` and `response`. Phases describe progress. Run states govern which transitions are legal.

| Run state | Control rule |
| --- | --- |
| `queued`, `running` | Queue, claim, execute. Only the live lease owner may commit progress. |
| `waiting_approval`, `waiting_input`, `paused` | Persist the wait condition and completed operations. Recheck input and access on resume. |
| `cancelling`, `cancelled` | Stop dispatch and await process and transaction settlement. Reconcile uncertainty before confirming cancellation. |
| `recovery_required` | Retain unknown outcomes, related resources and the review entry point. Do not declare completion. |
| `succeeded`, `failed` | This run has ended. Delivery can still fail review or lack required evidence. |

### Scheduling and concurrency

Track run, model, browser, process, review and maintenance capacity separately from workspace write leases. Return idle execution slots during approval, input and child waits. A waiting parent must release the last slot its child needs. Release exclusive write leases only after ruling out active effects, unknown outcomes and protected dependencies.

Prioritize cancellation, revocation and recovery, then foreground input, approvals, ordinary execution and maintenance. Raise priority as work ages and share capacity fairly across workspaces. Bound queues and apply backpressure without losing accepted work. In-memory notifications wake workers. Durable records rebuild their queues. Measure queue delay, claims, lock holds, model waits and execution separately.

<a id="harness"></a>

## Harnesses and context

Execution mode and acceptance strategy are independent. HyperAgent uses standard coordination. Each workspace order resolves its own execution settings. Both harnesses filter tools after authorization. Validate the [harness contract](../../contracts/runtime/harness.schema.json) and [execution limits](../../contracts/runtime/execution-limit.schema.json) separately.

| Workspace mode | Ordinary acceptance | Goal acceptance |
| --- | --- | --- |
| Minimal `sim` | One developer selects tools autonomously. Explicit requirements and relevant risks still trigger checks. | One developer, with all objective conditions tracked and mandatory independent review preserved. |
| Standard | Planning, specialist delegation, parallel development and workflows are available. | Recheck objective revisions, retaining independent judgments and focused repairs. |

The four minimal development tools are `read`, `write`, `edit` and `run`. `read` distinguishes files, directories and approved artifacts. `run` separates isolated validation from workspace commands. `search_tools` discovers permitted capabilities on demand, including `manage_context`, `ask_user`, `submit_verification`, `report_to_coordinator`, browser actions and MCP. Enforce exclusions at discovery, alias resolution and dispatch. Minimal mode has no development children. Use standard mode for parallel development.

### Model control of the working set

| Material | Who can change it | Persistence boundary |
| --- | --- | --- |
| System rules, original request, current requirements and unresolved constraints | Runtime and authorized user instructions | Keep versions. The model cannot release active hard constraints. |
| Working material, recent messages and result summaries | The model may inspect, pin, summarize, release and recall | Change future inputs. Preserve original text, receipts, approvals and checkpoints separately. |
| Older messages and large artifacts | Scoped references | Recheck access, version, ownership and digest on recall. Stale references cannot authorize edits. |
| Long-term memory | Memory service and user settings | Preserve session isolation and explicit sharing boundaries. Clearing context retains memory. |

`manage_context` supports `inspect`, `pin`, `summarize`, `release` and `recall`. Preserve [context generations and override rules](../guides/context.md). Near the actual model window, shorten retrievable results first and leave room for valid output. If required instructions still do not fit, explain the limitation and retain acceptance conditions.

Keep a stable prefix of system instructions, tool definitions, project constraints, history and settled tool batches where possible. Place new messages and transient information later. Apply cache policy only to the outgoing copy. Compare provider usage for development, coordination and review separately. Omit per-task token budgets, scheduled summaries, model calls for periodic progress and score-based mode changes.

<a id="models"></a>

## Model integration

### Separate provider, protocol and model

The [registry](../../resources/providers/provider_integrations.json) contains 83 integration entries and 18 protocol labels at baseline. The [bundle](../../resources/providers/bundled-provider-sdks.json) lists 15 integrations. Of the 66 entries declaring `openai_chat`, 57 currently use a native SDK. A shared protocol label suggests a candidate adapter. Authentication, tools, errors and usage require independent checks.

~~~mermaid
flowchart LR
  Agent[Agent Runtime] --> Binding[Selected provider and model binding]
  Binding --> Caps[Resolve model and endpoint capabilities]
  Caps --> Adapter[Select bound protocol adapter]
  Adapter --> Transport[Managed networking and credentials]
  Transport --> Provider[User-selected endpoint]
  Provider --> Stream[Parse deltas and finish reasons]
  Stream --> Agent
~~~

| Route | Design and boundary |
| --- | --- |
| OpenAI Responses | Evaluate the [async-openai streaming API](https://docs.rs/async-openai/latest/async_openai/struct.Responses.html) or a dedicated implementation. Preserve omitted fields, tool IDs, continuation, truncation reasons and cache settings. |
| Common protocols | Evaluate [rust-genai adapters](https://docs.rs/genai/latest/genai/adapter/enum.AdapterKind.html) for Chat Completions, Anthropic Messages, Gemini and Ollama. Require a [controlled HTTP client](https://docs.rs/genai/latest/genai/struct.ClientBuilder.html). |
| Configurable endpoints | Declare protocol, address, authentication, capabilities and parameter differences for verified compatible endpoints. A user-selected gateway is an explicit endpoint. |
| Specialized integration | Dedicated Rust adapters handle Azure deployments and identities, Vertex, Bedrock, asynchronous jobs and other distinct semantics. Missing parity blocks cutover. |

Requests carry a frozen binding revision, message blocks, tool definitions, output constraints, cancellation handle and request identity. Adapters translate the protocol. The transport resolves credential references and verifies endpoints, proxies, redirects and response bounds. Track streaming, parallel tools, multimodal and structured output, reasoning, caching, embeddings, context window and output maximum. Keep discovered, declared and verified capabilities separate. Omit parameters that depend on unknown capabilities. Block with a specific reason if a required capability is unavailable.

### Streaming contract

| Normalized event | Runtime action |
| --- | --- |
| `ResponseStarted`, `TextDelta`, `ReasoningSummaryDelta` | Show only public content supplied by the provider, in invocation order. Never synthesize an absent reasoning summary. |
| `ToolCallStarted`, `ToolArgumentsDelta`, `ToolCallCompleted` | Assemble concurrent arguments by call ID. Admit execution only after completion and validation. Never run truncated arguments. |
| `Usage` | Track input, output, cache reads and writes, reasoning, total and cost. Preserve provider accounting and source. Distinguish estimated and unavailable figures. |
| `Completed`, `Incomplete`, `Failed` | Preserve termination reason, request ID and recoverability. Duplicate terminal events cannot count usage or dispatch tools twice. |

Scope opaque continuation data to its session and endpoint. Keep it out of Studio, ordinary logs and other models. Encode `false`, `null` and omission distinctly. Never silently insert `strict`, lower output limits or switch models or providers. When delivery to the model is uncertain, reconcile provider request status and available receipts first. Retry only when safe. A local commit failure must never trigger another model request by itself.

Test discovery, chat, streaming chunks, tool round trips, embeddings, multimodal input, authentication, cancellation, rate limits, disconnection, usage, caching and configuration migration for each applicable entry. Use synthetic or redacted fixtures for repeated whitespace, truncation, injected parameters and cache regressions. Preserve [model routing](../guides/providers-and-models.md) and workspace overrides. Keep keys, full prompts and unrestricted responses out of test records.

<a id="security"></a>

## Permissions and isolation

### Authorizing one tool call

1. **Proposal.** A model can issue only a `ProposedAction`. A trusted adapter determines the tool, real paths, arguments, network destination, input and output scope and expected effects. A model's assertion of read-only behavior is insufficient.
2. **Effective permission.** Retain `workspace_readonly`, `workspace_full` and `full`. Apply user, workspace, session, order, child, run, tool and isolation limits. Distinguish hard denial, user confirmation and automatic admission. One-time approval cannot exceed a hard ceiling.
3. **Binding and recheck.** Bind grants to the normalized action, target identity, workspace, generation, permission revision, lease and applicable lifetime. Recheck edited arguments. Only the policy module can construct an `AuthorizedAction`. The executor rechecks immediately before the effect. Revocation, path changes and expiry invalidate that grant.
4. **Execution and settlement.** Use the chosen backend and record an `ExecutionReceipt`. Tool visibility, permission and system isolation are separate checks. If the required backend is unavailable, refuse the action. Never silently fall back to a more privileged host.

| Boundary | Required controls |
| --- | --- |
| Files and Git | Handle case, relative paths, symlinks, junctions, target replacement and the distinction between unlinking and deleting a target. Recheck handle identity, file version and expected digest for sensitive writes. Preserve the explicit instruction requirement for Git mutations. |
| Processes and containers | Obtain process-tree control before execution. Limit environment, inherited handles, working directory, inputs, outputs and network. Validate immutable inputs in private scratch space. Authorize containers and trusted host commands separately. |
| Browser | Verify host pairing, run owner, navigation, uploads, downloads, mounted services and isolated profile. Preserve accessible names, dynamic options, native touch, viewport and assertion receipts. |
| MCP and networking | Evaluate the [official Rust MCP SDK](https://github.com/modelcontextprotocol/rust-sdk). Validate local commands, remote destinations, purpose, credentials and trust level. Deny unrelated secret inheritance and file access expansion. |
| Workspace handoffs | Bind to exact files, versions, recipient and purpose. Stop new reads after withdrawal and recheck downstream evidence. A reference or path string confers no read rights. |

Keep Windows [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects) for process-tree control, and retain ownership, creation time and exit evidence for short-lived processes. Cancelling a Tokio handle cannot reliably stop work that has already entered a blocking task, as described in [Tokio's cancellation guidance](https://docs.rs/tokio/latest/tokio/task/fn.spawn_blocking.html). Stop dispatch, request cancellation, check the process tree, settle writes and receipts, then release eligible resources. Retain `recovery_required` when an outcome is uncertain.

<a id="storage"></a>

## Storage and recovery

### Write order and events

[SQLite transactions](https://www.sqlite.org/lang_transaction.html) allow one active writer at a time. A dedicated thread drains a bounded write queue. A separate pool serves reads and read-only connections serve checkpoint history. State tables record current facts, committed events support synchronization and audits, and checkpoints identify where to resume. Connect these records through a common commit boundary or explicit, verifiable version references.

| Write | Safe optimization | Preserve |
| --- | --- | --- |
| Text deltas, heartbeats and progress | Coalesce adjacent unacknowledged fragments or redundant updates within an attempt. | Order, acknowledgement position, cancellation boundaries, final messages and usage. |
| Model registration, context observations and phase changes | Combine redundant reads and related writes in one logical transaction. | Call identity, input revision, ownership and atomicity. |
| Checkpoints and large artifacts | Chunk, compress and deduplicate outside the transaction. Verify staged artifacts before committing references. | Complete logical snapshots, parent relationships, pending writes, reference counts, rollback and recovery checks. |
| Approvals, leases, external operations, verification and terminal states | Commit at their own legal boundaries. Revalidate versions before committing. | Keep authorization and effect boundaries intact. Receipts must agree with state. |

Never hold a transaction while waiting for a model, network, user, directory scan or bulk compression. Retry a busy write only when it demonstrably never began. Reconcile interrupted commits first. Release WAL snapshots when closing cursors. Long lists must not occupy a write connection. Bound file and message buffers and apply backpressure. Remove orphaned artifacts only after ruling out leases, references and recovery dependencies.

Preserve HTTP routes, status codes, errors, ETags, `If-Match`, `Idempotency-Key` and pagination. Identical content under the same key returns the original result. Reject a different payload under that key. SSE publishes committed events only and tolerates duplicate delivery. Preserve [subscription scope and snapshot reconnection](../reference/api/api-events.md). Resume with an opaque `Last-Event-ID`. A 410 for an expired cursor points to a new snapshot. Invalidate old cursors when the database generation changes. Keep message references, forks, per-turn changes and navigation in both directions between checkpoints and diffs.

### Crashes during external operations

~~~mermaid
sequenceDiagram
  participant R as Runtime
  participant D as Authoritative store
  participant X as Controlled executor
  R->>D: Commit operation identity, input digest and scope
  D-->>R: Registered
  R->>X: Request execution with current generation and lease
  X->>X: Recheck target and perform effect
  X-->>R: Verifiable result
  R->>D: Commit receipt, state and event atomically
  D-->>R: Confirm commit position
  Note over R,X: Reconcile interruptions using the original operation identity
~~~

| Original state | Action on restart |
| --- | --- |
| `not_started` | Reschedule after proving the operation never reached the executor. |
| `running` | Find the original process, request identity, receipts and resource ownership. Move to `unknown` if unresolved. |
| `succeeded` | Use the confirmed result. Do not repeat the operation. Assess its eligibility as current evidence separately. |
| `failed` | Record actual effects and apply the remaining retry policy. Failure does not guarantee unchanged external state. |
| `unknown` | Preserve the operation, affected resources and reconciliation path. Wait for human review if the outcome cannot be established. |

**Example.** Power fails after a file replacement and before receipt commit. Check the original operation, working copy, file version, expected before and after digests and trusted execution record. Reconstruct a receipt only when the effect can be attributed to this write. Matching bytes alone cannot identify the writer. If unresolved, block another overwrite and protect the relevant write lease. Apply the same principle to billable model calls, external MCP actions and processes.

On startup acquire exclusive directory ownership, check versions and interrupted maintenance, restore lease and task relationships, reconcile in-flight effects, inspect working copies and checkpoints, then rebuild the runnable queue. Keep paused tasks paused. Independently check database and run generations, permission revisions, lease tokens, child execution generations, input revisions and delivery versions.

<a id="history"></a>

## Historical data and checkpoints

### New format

Version the database, run state, checkpoints, events, evidence and model messages independently. Specify serialized fields and compatibility rules in contracts. Avoid dependencies on Rust memory layout, enum ordinals or SDK objects. Retain identity relationships from the [checkpoint reference](../../contracts/runtime/checkpoint.schema.json).

| Checkpoint contents | Checks before continuation |
| --- | --- |
| Format and runtime versions, thread, namespace, checkpoint and parent | Interpretable versions, intact chain and references owned by the target session. |
| Run identity, generation, configuration digest, phase and next step | Same accepted instructions and applicable policy. |
| Context and message references, pending input, children, approvals and operations | No lost work or repeated confirmed actions. Recheck live permissions. |
| Working copy, file snapshots, review state, evidence references and commit position | Matching inputs, preserved invalidation reasons and consistent cursors and records. |

Store large content by digest. Separate logical snapshots from physical storage and keep every protected recovery point fully reconstructible. Test field order, numbers, Unicode, times and nulls in legacy canonical JSON as well as compressed chunks, digests and pending writes. Mark new encodings explicitly. Never present a recomputed digest as an original receipt.

### Exporting and importing legacy data

The existing store checks the LangGraph version. [Legacy checkpoints](../../adapters/storage/internal/persistence/checkpoint_io.py) contain [framework-serialized state and pending writes](https://reference.langchain.com/python/langgraph/checkpoints). Reading SQLite rows alone cannot establish resumability.

~~~mermaid
flowchart LR
  A[Stop service and verify a consistent backup] --> B[Isolated exporter matching the legacy version]
  B --> C[Versioned bundle and manifest]
  C --> D[Import into a separate Rust profile]
  D --> E[Compare records and exercise recovery]
  E -->|Pass| F[Await fresh snapshot checks and cutover in phase I]
  E -->|Fail| G[Quarantine candidate and retain source]
~~~

Run the exporter in isolation with an allowlist of known types and no network, models, plugins or task execution. Report unknown or unsafe records individually. Preserve source IDs, versions, field semantics, relationships, content digests and provenance in the bundle. Carry credential references without plaintext secrets. The importer checks paths, sizes, versions, digests, foreign keys and repeat imports. Journal progress for safe interruption and continuation.

| Data | Success criteria |
| --- | --- |
| Workspaces, configuration, models, credentials and long-term memory | Paths, aliases, scopes, inheritance, overrides and explicit nulls remain intact. Secure references resolve or have a confirmed replacement binding. |
| Sessions, messages, quotes, forks, attachments and diffs | Identities, versions, parent relationships, digests and original navigation work. |
| Goals, orders, verification, reports and deliveries | Preserve decisions, observations, scope, independent reviewers, versions and withdrawals. Import cannot improve a verdict. |
| Completed checkpoints | Compare each previously available inspection, preview, restore or branching operation. |
| Paused, approval-pending, input-pending and resumable work | Restore equivalent control points and pending relationships. Verify the next legal step and the operations that must not repeat. |
| Unknown effects, stale evidence and old backups | Unresolved states remain unresolved, invalidation reasons are visible and backups have a verified restoration path. |

Block cutover if any previously valid recovery path lacks an equivalent conversion. During migration the old service retains authority over the source. Keep legacy conversion tools and compatibility material separately. The production Rust package contains neither the old service nor a Python fallback runtime. See [phase H](../roadmap/core-service-rust-migration.md#phase-h) and [phase I](../roadmap/core-service-rust-migration.md#phase-i) for the cutover boundaries.

<a id="coordination"></a>

## HyperAgent coordination

Retain [existing conversation rules](../guides/hyperagent.md). Chat does not dispatch work. Explicit follow-ups append to the original goal even after delivery. Ambiguity triggers only a clarification. An explicit new task creates one goal. New permission and Goal settings apply only to new work. Follow-ups inherit their original scope and subsequent restrictions. Private context stays separate across sessions.

Before dispatch, associate substantive requirements in the original request with owners and participants. Keep compound conditions together. Punctuation and conjunctions cannot become requirements. Workspaces use their own frozen model and execution settings. HyperAgent owns the combined conclusion and must not dispatch another order solely for aggregation.

**Example across workspaces.** Data publishes version 1, Service consumes it to build an API, and Web saves and reopens a record through that API. Bind each delivery to the source workspace, order, run, version, digest, allowed recipient and actual consumption receipt. When Data publishes version 2, invalidate dependent Service and Web evidence along the consumption chain. Independent documentation checks remain valid. Offering an unread file cannot satisfy joint verification. Revocation stops further reads and preserves history and invalidation reasons.

Derive milestones and blockers from committed events, trusted tool outcomes or existing workspace replies. Deduplicate by goal revision, order, run generation and phase. Deliver directly in chat with source links and no extra model call for progress. Ordinary delegations can summarize finished, failed and unfinished work first. Explicit verification requests, Goal, handoffs and recovery checks retain separate decisions. Respect visibility rules for links and restricted explanations after archival.

Preserve workflow definition versions, node identity, input types, branches, approvals and recovery positions. Workflows, skills and child tasks use the same execution authorization and receipts.

<a id="verification"></a>

## Formal verification

Retain original wording, ownership, criteria, required observations and independence in the [verification report contract](../../contracts/schemas/verification-report.schema.json). Trace each verdict through **request → criterion → assertion → receipt → input snapshot and environment**. The model submits a judgment. The service validates evidence identity and applicability. Store original requirements, facts and successive decisions separately.

| Scenario | Required or excluded evidence |
| --- | --- |
| Read-only audit | Check explicit requirements even when intent classification says verification is unnecessary. Validate actual source reads, line numbers and reader identity. Listings, failed reads and paraphrases do not count. |
| CLI and data | Require named tests, reachable assertions, real entry points, native launch records and matching snapshots. One launch cannot prove a restart. Distinguish success, business rejection and transient faults on retry. Check the original state after failure. |
| Browser | Match actual actions to assertions. Check options by accessible name and compare the effective viewport with content width. Record narrow layout, touch, refresh, corrupt saves and writes after recovery separately. Screenshots cannot replace behavior. An emulated viewport cannot prove physical device support. |
| Evidence reuse | Original and current permissions, owner, command, closed inputs, environment and policy must still match. Count repeated assertions once. Recheck only missing or invalid observations. Preserve independent review requirements. |
| Benchmarks and handoffs | Preserve [benchmark reuse conditions](verification.md). Reference the original process. Even when only the timeout changes, check both limits and the original digest. Never ignore a newer failure. Require consumption of the exact handoff version. |

Keep passed, failed, blocked and invalidated results distinct. Use static analysis only for suggestions and diagnosis. A new version, wrong owner, missing source or duplicate evidence cannot confer a pass.

- **Missing references only.** Prefer scoped read-only citation repair. When a report reaches 64 items, carry missing original IDs separately. Preserve observed defects. Citation repair does not consume a writable repair attempt.
- **Missing execution or actual defects.** Request the necessary controlled check or use a remaining repair attempt. Avoid identical blocked reviews when inputs and valid observations have not changed. Keep existing handling of transient infrastructure failures.
- **Normal mode.** After two independent reviews in the same development task and run generation, apply the [closing conditions](verification.md) to assess whether the main task may close. Allow at most one read-only closing review only for isolated automatic verification when independent judgment remains necessary and ownership and policy match. Account for its model usage separately. Return gaps and a recovery point if proof is unavailable.
- **Goal mode.** Track all active requirements, independence and invalidation across rounds. Normal closing logic cannot replace mandatory independent review. The final answer, formal verdict and Markdown export refer to the same decision version.

[Implementation sequence, quantitative baselines and cutover criteria](../roadmap/core-service-rust-migration.md)

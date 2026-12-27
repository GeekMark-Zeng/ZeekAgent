---
status: planned
reviewed: 2026-12-27
---

# CoreService 2.0 migration plan for Rust

[简体中文](core-service-rust-migration.zh-CN.md) · [Handbook](../README.md) · [Architecture and decisions R01–R08](../architecture/core-service-rust.md)

**Keep the existing service responsible for daily data until recovery, isolation and compatibility are demonstrated.** The development build now packages the Rust candidate. The [verification record](../verification/rust-port.md) distinguishes completed checks from outstanding work. Use an [isolated profile](../guides/studio-development.md) for trials. Phase I still requires a separate cutover decision. The [recorded scope](decisions.md) and targets below remain in force.

## Release checks on 27 December 2026

A working Windows candidate exists. The following checks describe its evidence. A missing environment still blocks retirement.

| Phases | Verified | Open items |
| --- | --- | --- |
| A–B | The [Windows contract check](../verification/rust-port.md#windows-gate) matched all 243 operations. Local measurements cover the writer, claims and process tree. | The original Python workload exited unexpectedly once. Keep the failed run with the paired results. |
| C–D | Controlled transports cover 84 of 86 protocol combinations. Studio used the same OpenAI binding for discovery and two live tasks. Windows isolation and the browser worker ran on the host. | Trusted Azure CLI, Apple Foundation, SpendGuard and additional provider environments need evidence. The Linux guard still needs a linked binary and a real engine. |
| E–G | Four [live tasks](../verification/results.md) and [offline handoff tests](../verification/rust-port.md#current-candidate) cover dispatch, review, self-directed replies, input feedback and evidence reuse. | Both formal runs stayed open. The two Sim v3 runs completed without a formal gate. The latest feedback refinement was tested offline. |
| H | Compatibility cases for current-10 through current-26 and a stopped copy of user history were checked. The development profile passed paired activation. Rollback tests used isolated data. | Any other activation needs a fresh stopped export and a matching backup. |
| I | The packaged service ran with only System32 on its search path. The installed development toolchain was available separately for project work. | A clean Windows installation, deployment review and the [two-window limit](../verification/rust-port.md#current-candidate) remain open. The [development profile](../verification/rust-port.md) is in native observation. |

## Phases and dependencies

~~~mermaid
flowchart LR
  A[A Baseline and prototypes] --> B[B Service and storage]
  B --> C[C Model protocols]
  B --> D[D Controlled tools]
  C --> E[E Single agent]
  D --> E
  E --> F[F Formal verification]
  F --> G[G Coordination and workflows]
  G --> H[H Migration rehearsal]
  H --> I[I Production cutover]
~~~

| Phase | Reviewable deliverable | Person-months |
| --- | --- | ---: |
| [A](#phase-a) | Behavior inventory, comparison fixtures and four prototype findings | 2–4 |
| [B](#phase-b) | Independently bootable service, transactions and events | 5–8 |
| [C](#phase-c) | Model interface, protocol adapters and capability matrix | 6–11 |
| [D](#phase-d) | Controlled tools, Windows isolation and browser integration | 7–12 |
| [E](#phase-e) | Single-agent execution with pause, cancellation and recovery | 5–9 |
| [F](#phase-f) | Traceable verification and targeted repairs | 6–11 |
| [G](#phase-g) | Standard mode, HyperAgent, workflows and handoffs | 7–12 |
| [H](#phase-h) | Repeatable offline conversion, restoration and rollback rehearsals | 5–11 |
| [I](#phase-i) | Final Windows build, cutover record and legacy service retirement | 5–10 |
| Total | Includes implementation, testing, review, migration and documentation | **48–88** |

These estimates describe effort without committing to calendar dates. Allocate about 4–7 person-weeks within A to the highest risks. Re-estimate after A and B using measured throughput and outstanding gaps. C and D can proceed in parallel. Freeze legacy fixtures in A, add conversion cases throughout and rehearse them together in H. Only I takes ownership of live data.

### How each phase earns approval

- **Isolation.** Keep the original service responsible for its database. Use separate directories, ports, credential scopes, temporary workspaces and queues for the candidate. Each directory has one writer. Offline comparisons use fixed inputs and controlled receipts. Never mirror paid requests or duplicate external effects.
- **Review.** The owner records requirement IDs, legacy behavior, replacement modules, positive and negative cases, build and data versions, results and rollback evidence. A second reviewer checks affected authorization, recovery and verification boundaries. List unknown, uncovered and skipped cases separately. None count as passes.
- **Failure.** Stop the phase on unauthorized access, data loss, duplicate effects, false acceptance or failed recovery. Perform the rollback below and verify the original path. Retain redacted diagnostics, pending operations and recovery material. After a fix, rerun failures, related boundaries and the rollback path before dependent work starts.
- **Comparison.** Explain baseline changes and record differences. Update both languages, the interface matrix and verification record at each phase. Never lower model output limits, reduce concurrency, lengthen timeouts or omit required review to pass.

<a id="phase-a"></a>

## A · Capture behavior and investigate four critical risks

**Implementation**

Use the [architecture baseline](../architecture/core-service-rust.md#scope) to map user actions to interfaces, persistence and recovery across Studio, the CLI, the SDK and both managed and external services. Of 909 Python test files, 801 import product modules directly. Separate reusable external assertions, behavior that needs black-box tests and internal invariants to rebuild in Rust. Capture deterministic clocks, identifiers, controlled requests and outcomes without credentials or private content.

| Prototype | Acceptance criteria |
| --- | --- |
| Historical recovery | Export a checkpoint with pending writes from a stopped copy. Resume one legal step in the candidate kernel without repeating completed effects. Quarantine broken chains and unknown formats. |
| Model protocol | Exercise text, fragmented tool arguments, usage and finish reasons in a controlled Responses stream. Interruptions, truncation and duplicate fragments cannot trigger incomplete calls. |
| Windows isolation | Allow an authorized operation, deny directory escapes and unauthorized network use, and verify process-tree cleanup. Recognize unknown outcomes after an interruption. |
| Shared writes | Measure queue delay, actual lock holds, claims and memory under the [original workload](#performance). Establish comparability and locate bottlenecks. Keep prototype results separate from final benchmarks. |

**Acceptance**

Freeze a baseline and difference list for 196 paths, 243 operations, 546 schemas and 42 event types. Map each existing behavior to an owner, verification method and blocking severity. Require reproducible results and failure cases for all four prototypes. Revise and review the design if a key invariant cannot be demonstrated. Viewing a checkpoint does not establish recovery.

**Rollback**

Stop expansion if a critical prototype fails. Disable prototype entry points, check for remaining executors and outstanding external requests, quarantine test data and recheck original startup and representative sessions. Retain the baseline and findings. Leave user databases untouched.

<a id="phase-b"></a>

## B · Establish the native service, contracts and storage

**Implementation**

Create a Cargo workspace along the [module boundaries](../architecture/core-service-rust.md#scope) with a root manifest, lockfile, build and dependency checks. Connect the supervisor, CLI, readiness, workspaces, sessions, messages, artifacts and SSE. Implement exclusive directory ownership, version checks, a single write queue, read-only history, transactional events and recovery journals. Mark unmigrated operations explicitly unavailable. Never forward them to the old service.

**Acceptance**

- In a separate profile exercise cold start, health, session creation, message submission, stream reconnection, paginated history, shutdown and restart. A second service cannot take the same directory. Closing Studio leaves independent external services running.
- Compare status codes, JSON, errors, ETags, pagination, idempotency keys and event order per migrated interface. Repeat requests return original results, conflicts are rejected, expired cursors lead to a snapshot, and stale generations cannot commit.
- Inject failures around transaction commit, before notification and after writing an artifact. Require no partial business records or dangling active references. Reconnection loses no committed events and duplicate delivery creates no duplicate display. Separate storage timings under the original workload from end-to-end results.

**Rollback**

On contract drift or inconsistent storage stop candidate entry points, reconcile pending transactions and process ownership, and preserve the copy. Point the isolated client back to the matching old service and test database. Recheck sessions and event resumption. Never open the candidate database with the original service.

<a id="phase-c"></a>

## C · Implement model protocols and metering

**Implementation**

Build the [common model interface](../architecture/core-service-rust.md#models), then verify Responses, Chat Completions, Anthropic, Gemini, local endpoints and specialized cloud authentication. Map authentication, discovery, input and tool capabilities, transport, continuation, usage, errors and replacements across the 83 integrations, 18 protocol labels and 15 bundled entries. Reuse validated adapters for compatible endpoints. Add dedicated adapters only for distinct protocol, credential or transport behavior.

**Acceptance**

- Map every supported capability to an equivalent implementation and evidence. Distinguish working, previously limited and unverified cases. Missing required adapters, cloud identity checks or environment validation block the affected cutover. Offline simulation cannot count as a live pass.
- Exercise stream fragments, parallel tool correlation, Unicode, images, structured results, caching, cancellation and usage. Test omitted parameters separately from explicit values. Truncation and unknown finish reasons cannot produce success or tool execution.
- Keep credentials out of logs and model context. Reject unauthorized proxies, redirects and endpoints. Reconcile rate limits and interruptions by operation identity. Never switch models silently, lower output limits, duplicate billable requests or double-count usage.

**Rollback**

On misrouting, potential credential exposure or unknown request outcomes stop new traffic to the adapter, revoke temporary grants and reconcile in-flight requests with redacted identifiers. Restore the original test configuration and check offline fixtures through the old path. Never resend automatically to another endpoint.

<a id="phase-d"></a>

## D · Migrate tools, permissions and isolation

**Implementation**

Unify [discovery, approval, execution and settlement](../architecture/core-service-rust.md#security). Migrate file operations, search, editing, Git, processes, network access, MCP, skills and the browser bridge. Preserve working copies, path leases, change previews, undo, external operation registration and process-tree cleanup. Package browser resources separately and preserve native input and evidence provenance.

**Acceptance**

- Exercise the same operation under read-only access, workspace access, explicit denial, one-time approval, tightened grants and expired leases. Aliases, child tasks and MCP cannot bypass scope. README files and tests can be created inside authorized write boundaries.
- On Windows test links and directory reparse points, target replacement before execution, concurrent writes, external paths, restricted networks, unpaired browsers and cross-session reads. Denied operations produce no external effect.
- Test cancellation, crash and restart for short and long processes and grandchildren. Check exit evidence, copies, receipts and leases. Unknown outcomes block conflicting writes. Repeat touch, file selection and session isolation scenarios.

**Rollback**

On a boundary breach or failed cleanup stop candidate tool dispatch and revoke its credentials and browser pairing. Stop only process trees with proven ownership. Protect unresolved writes and leases until the files and processes are reconciled. Recheck allow and deny cases in the old isolated profile.

<a id="phase-e"></a>

## E · Complete single-agent execution and context management

**Implementation**

Implement the [deterministic kernel](../architecture/core-service-rust.md#runtime), minimal mode, execution slots, four core tools and permission-filtered discovery. Integrate streaming messages, context management, memory boundaries, pause, follow-up, approval, stop and working-copy recovery. Persist versioned control points. Keep tasks requiring verification pending until the formal verifier is available.

**Acceptance**

- Use fixed model events to read, write, edit, run and reply from an empty directory. Identical state and input yield identical decisions. Sim v3 has one developer, no delegated development and no required reviewer. Test Standard, Goal and previously frozen reviews separately.
- Test `inspect`, `pin`, `summarize`, `release` and `recall`. Under context pressure preserve user wording, mandatory conditions and recoverable references. Compare stable prefixes on fixed inputs and prevent recall of private material from another session.
- Restart after model responses, file replacement, approvals, checkpoints and cancellation. No repeated completed steps, automatic resumption of paused work or starvation by waiters. Late results from a previous generation cannot affect a newer run. Pass the relevant [fault checks](#faults).

**Rollback**

On duplicate execution, lost context or starvation suspend new claims and outbound calls, then reconcile run generations and in-flight effects. Preserve candidate checkpoints and return to component checks proven in B–D. The old service continues only its own tasks and cannot accept candidate runs directly.

<a id="phase-f"></a>

## F · Preserve verification and repair standards

**Implementation**

Implement the [evidence and verification chain](../architecture/core-service-rust.md#verification). Record request text, criteria, assertions, observations, input snapshots, environment, owners and independent reviewers separately. Migrate read-only citation repair, selective invalidation, benchmark reuse, repair limits, normal closure, Goal review and Markdown export. Preserve [existing rules](../architecture/verification.md).

**Acceptance**

- Keep the original [meeting-room run](../verification/results.md) `sundial-1220c` open at its final 11/19. Replaying three reports on the same snapshot yields coverage of 17/17, 16/17 and 17/19. Retain both blockers. Reject legacy process receipts in a different environment. Recalculated coverage cannot rewrite the original verdict.
- Reject mismatched owners, run generations, file digests, line numbers, execution environments or reviewer identities. Count repeated assertions once. Read-only citation repair consumes no writable repair attempts. Observed defects survive and an earlier success cannot mask a later failure.
- Replay positive and negative benchmark reuse cases, read-only handoffs, CLI exceptions, LumenBoard options and overflow, and desktop, narrow-screen touch and recovery checks on both archived P4 artifacts. Retain the original P4 observations (8/8) and their input evidence. Missing actions or writes after recovery must block acceptance.
- Verify passed, failed, blocked and invalidated states in both normal and Goal modes. Developers cannot certify their own work when independent review is required. Exhaustion returns a defined state without looping on unchanged inputs. UI, report and receipts resolve to the same revision.

**Rollback**

On any false pass freeze affected closure and exports, flag affected decisions for review and retain original receipts and decision history. Restore isolated fixtures for the previous verified evaluator. Recalculate only affected evidence chains. Never write unverified results to the source database or automatically repeat checks with side effects.

<a id="phase-g"></a>

## G · Restore standard mode, HyperAgent and workflows

**Implementation**

Integrate standard planning, child tasks, parallel execution, workflow nodes, memory and tool extensions. Implement [coordination sessions and work orders](../architecture/core-service-rust.md#coordination), handoff grants, consumption receipts, summaries, pause and recovery. Workspaces develop under their own policies. HyperAgent owns the combined conclusion. Complete the remaining application and desktop surface including archival, deletion, retention, backups, exports and configuration inheritance.

**Acceptance**

- Exercise five turns covering chat, delegation, explicit follow-up on completed work, ambiguous input and an explicit new task. Follow-ups stay with the original goal. Clarification dispatches nothing. An explicit new task creates exactly one goal. Its permissions and Goal settings leave the old goal unchanged.
- The five-workspace scenario creates exactly five development orders with no extra order for aggregation. Assess the original eight conditions individually in the seven-workspace scenario. A fixed positive fixture with sufficient evidence passes 8/8. Revoking upstream access or changing versions invalidates only the affected consumption chain.
- Show factual milestones, important blockers and the final conclusion without refreshing. Progress generates no extra model calls. Duplicate delivery and restart leave one visible final result per goal. Ordinary summaries cannot replace explicit verification.
- Preserve typed inputs, versions and ownership across branching, approval and node restart. Keep a scheduling path available during parent-child waits. No unauthorized reads or writes across workspaces. No unexplained differences in supported interfaces and client flows from A.

**Rollback**

On duplicate dispatch, wrong ownership or unauthorized handoffs stop new orders and further consumption. Reconcile pending tasks, versions, children and write leases by goal and order. Preserve independent valid results and withdrawals. Restore verified single-agent checks in isolation. Never silently convert a multi-order task into a single task.

<a id="phase-h"></a>

## H · Rehearse data conversion and recovery

**Implementation**

Rehearse [offline export, import and reconciliation](../architecture/core-service-rust.md#history) on quiescent copies. Inventory the database, WAL, consistent backups, attachments, artifacts, snapshots, working copies and secure credential references. Check free space and restoration paths. Never manipulate active SQLite files directly. Follow [existing maintenance rules](../guides/recovery.md) with matching isolated legacy tools.

| Source | Before conversion |
| --- | --- |
| `current-10` | Run the original `compact` path on a protected copy. Verify the output and subsequent upgrade path. |
| `current-11`–`current-25` | Back up first, then upgrade offline within the supported range and verify. |
| `current-26` | Verify the original revision and framework compatibility without rewriting it, then export. |
| Older, unknown, newer than supported, damaged or interrupted maintenance | Stop conversion. Use supported tools and maintenance journals. Any unverifiable record blocks cutover. |

Use the old environment to export a versioned bundle with digests. Import into a new Rust directory only. Reconcile by data class. Test repeat imports, interruption and continuation. When an implementation change affects database revision or framework compatibility, include `%LOCALAPPDATA%\dev.zeekagent.studio\core-dev` in that change under the [development database guide](../guides/studio-development.md). Rehearse in isolation, stop the service, perform offline maintenance on the existing database and verify it. Keep migrations out of application startup. Live cutover remains subject to I.

**Acceptance**

- Check SQLite integrity, foreign keys, counts, IDs, parent relationships, content digests, credential resolution, evidence versions and visibility. Every difference has a reproducible explanation. Zero unauthorized changes. Restore each supported version and open old workspaces, sessions, checkpoints, diffs and verification records.
- Exercise paused, input-pending, approval-pending and parent-child work as well as unknown outcomes. For previously resumable samples, take a legal next step in isolation and verify forbidden actions stay blocked. Displaying records alone is insufficient.
- Rehearse backup validation, restoration, status checks and activation. Inject low disk space, damaged chunks, missing credentials, conversion interruptions and interrupted switches. Repeated import creates no duplicates. The source backup restores independently. Journals identify a safe continuation or rollback.

**Rollback**

Block takeover on a missing recovery path, failed check or change in the source. Stop conversion and isolate the candidate directory. If untouched, verify the source using its matching build. If maintenance started, use the journal to select `recover finish` or `recover rollback`. Use `validate`, `restore`, `status` and `activate` as needed. Never splice databases, WAL files or attachments across generations. Retain dependent recovery copies and user backups.

<a id="phase-i"></a>

## I · Switch the final build and retire the old service

**Implementation**

1. Build the server, supervisor, CLI, offline maintenance tools, browser assets and desktop package from the same revision. Preserve the root `npm start`, `npm run desktop:dev`, `npm run desktop:run`, `npm run desktop:pack` and `npm run desktop:build` entry points. Proposed Rust development commands are `cargo run -p zeekagent-server` and `cargo test`.
2. Run [comparisons](#performance), [fault drills](#faults) and [task verification](#tasks) on the final build in isolation. Confirm the actual build digest, compatibility inventory, backup, rollback owner and downtime window. Never promote a stale rehearsal copy.
3. Stop admission, reconcile outstanding effects, stop the legacy service and acquire exclusive ownership. Repeat H on the latest consistent snapshot. Record source generation and last commit position. Have the maintenance tool journal the switch, bind a matching build and data directory, and start with external effects disabled for validation.
4. After read-only reconciliation activate the new generation, verify that stale instances and cursors cannot write, then reopen admission. Record the first new write and the first potentially external effect. After observation and recovery drills, remove legacy runtimes, dependencies, asset lookups and forwarding paths from production. Retain separate offline conversion tools and recovery material still needed.

**Acceptance**

- On a clean Windows machine without Python verify the service, native CLI, chat, tools, approval, denial, coordination, verification, export, restart and recovery. Separately confirm Python and Node.js projects still run with their own toolchains. The production package contains no CPython, LangGraph, LangChain or startup path requiring the legacy service.
- Check all supported contracts, historical data and native window interactions. Cover managed and external services, reconnect, multiple windows, relaunch during exit, upgrade, old messages and quotes, checkpoint restore, diffs, dispatch and cancellation. Check service and child process cleanup by ownership.
- Pass all mandatory checks below. Rehearse rollback before, during and after cutover. Document missed performance targets and their impact. Unexplained regressions block release. Missing required capabilities, weaker permissions or verification, and failed recovery block cutover.

**Rollback**

| When an issue appears | Recovery action | Confirm before reopening |
| --- | --- | --- |
| Before cutover | Stop the candidate and keep the original build bound to its directory. | Unchanged source, healthy original service and working representative sessions. |
| During cutover or after activation, with proof of no new business writes or external effects | Close both entry points, restore the original binding from the journal and isolate the candidate. | Single owner and consistent generation, commit position, files and original backup. |
| New writes, credential changes, external effects or uncertainty about changes | Suspend admission and outbound actions. Preserve both generations, artifacts and operation journals. Prefer a corrected Rust build. Only a verified reverse converter may transfer the delta to a new copy for itemized reconciliation. | No accepted input lost, approvals and effects attributed, unresolved resources protected and usable recovery points. Remain in maintenance if these conditions fail. |

**Never overwrite post-cutover work with a stale backup.** Database restoration cannot undo charges, external sends or workspace writes. Remove obsolete migration scratch copies only when dependencies have cleared. Preserve user backups and materials of uncertain purpose.

<a id="performance"></a>

## Measurements and release criteria

Use [historical Windows measurements](../verification/stability.md) as a reference. Remeasure the old build on the same host during migration and report it alongside historical values. Rust targets assess expected benefits. Investigate, optimize and retest each missed target. Historical data alone cannot establish a speedup.

| Metric | Historical | Rust target |
| --- | ---: | ---: |
| Median elapsed time at 24 concurrent executions | 41.25 s | ≤ 30 s |
| Write queue wait P95 | 859.21 ms | ≤ 300 ms |
| Order claim P95 | 971.19 ms | ≤ 400 ms |
| Peak service working set | 403.86 MiB | ≤ 200 MiB |
| Working set after release | 341.09 MiB | ≤ 150 MiB |
| Two-window panel expansion P95 | 61.7 ms | ≤ 60 ms |
| Two-window detail load P95 | 154.5 ms | ≤ 100 ms |

- **Same host.** Run `npm run eval:load` using the [existing method](../verification/README.md). Fix Windows, hardware, power settings, Electron, fixtures, timeouts and isolated directory conditions. Alternate at least three paired measurements, balancing order. Publish every run and take the median of per-run P95 values. Report both service and process-tree costs so memory moved to a separate process stays visible.
- **Original 24-slot workload.** Each run uses 2 goals with 14 orders each, 24 execution slots, 10 model slots, 142 local requests and business and process timeouts of 120 and 200 seconds respectively. Reach 24/10, pass 28/28, verify both goals independently and produce one final notification per goal. Retain failed runs. Use 48 and 64 only to explore capacity.
- **Restart and memory.** Run 40 rounds of 10 orders. Restart after round 20. Require 400/400, no new idle model requests, intact databases and valid foreign keys on both shutdowns, and no leftover browsers. Observe private memory, allocated and committed native heap, SQLite, handles and threads. Short tests cannot establish a long-term absence of leaks. The 24-hour replay under V05 remains separately deferred.
- **Interaction.** Share a service between two Studio windows. Open 481 messages and an 80,000-line diff in one. Complete 20 read-only orders across 5 workspaces in the other. Repeat 24 real clicks and record P95, maximum, rendering and service wait. Keep live model work separate from offline load.

<a id="faults"></a>

## Required fault tests

| Injection point | Pass condition |
| --- | --- |
| SQLite busy, full disk or lost commit acknowledgement | Reconcile commit position and idempotency keys. Preserve every confirmed result exactly once. |
| File replaced, process started or model request received, receipt lost | Reconcile by original operation. Protect resources and wait on unknown outcomes without blind retries. |
| Revoked approval, changed path or late previous run | Reject stale authority at the last execution boundary. Older results cannot overwrite new state. |
| Broken checkpoint chain, missing attachment or damaged backup | Block affected recovery with a visible reason and preserve the last valid copy. |
| SSE reconnect, duplicate submission or coordinator restart | Deduplicate goals, orders, receipts and final notifications separately. Legitimate pending work can continue. |
| Withdrawn handoff, dependent reviewer or changed evidence source | Retain history, invalidate current decisions correctly and recheck only outstanding items. |

<a id="tasks"></a>

## Live tasks and acceptance records

Start with fixed offline replays. Live runs require separate agreement on provider, data scope and cost. This plan authorizes no calls. Untested models, cloud identities and platforms remain unverified.

| Scenario | What to check |
| --- | --- |
| [Meeting-room system](../../evals/scenarios/meeting-room.json) | Use the [same model and prompt](../verification/results.md) in independent sessions and empty directories. Change only the directory name. No follow-up or manual retry. Compare actual delivery, concurrency, error paths, repeated observations, usage and cache hits. Report formal results only for tasks that ran formal checks. |
| Read-only audit and Goal | Check actual reads, source lines, independent review, traceable references and unchanged workspace contents. |
| Five-workspace development and seven-workspace handoff | Compare order count, concurrency, consumption receipts, revocation, progress and final conclusions against actual outcomes. |
| Browser and recovery | Prefer preserved LumenBoard and P4 artifacts. Test desktop, narrow layouts, touch, corrupt saves and recovery separately. Never reuse another environment's verdict. |

Record build, mode, model, permissions, prompt revision, input digests, elapsed time, successful and attempted tools, child exits, repeated reads and benchmarks, repair attempts, and measured input, output and cached tokens per run. Separate development, coordination and verification. Divide cached input by total input using matching accounting conventions. Mark missing usage as unknown. Compare coverage of the original requirements and inspect delivery quality alongside counts. Retain failures and human interventions. A single sample cannot attribute a change in model quality to the architecture.

[Architecture](../architecture/core-service-rust.md) · [Current verification methods](../verification/README.md)

---
status: current
reviewed: 2026-12-29
---

# CoreService compatibility record

[简体中文](rust-port.zh-CN.md) · [Handbook](../README.md) · [Verification guide](README.md)

Use the matrix to decide which claim a check supports. A contract match proves that clients can address an operation. An end-to-end test must still demonstrate its effects and failure cases.

[API](#public-surface) · [Coverage](#behavior-and-limits) · [Windows](#windows-integration-checks) · [Restoration](#what-the-packaged-client-restored) · [Regressions](#regressions-caught-by-the-side-by-side-review) · [Round five](#28-december--fifth-sample-on-windows) · [Safe recovery](#restore-safely)

**For an existing profile**, start with [offline migration and identity binding](../guides/profile-migration.md) and check the actual database against the [cutover guide](../guides/profile-cutover.md). This record applies to the stated builds and test inputs.

## Public surface

[Compare the client and server](../../tooling/development/service-inventory.mjs) with the [frozen release inventory](../../evals/scenarios/core-service-v1.json). The inventory contains 196 paths, 243 operations, 546 schemas and 42 event types. The checker compares route identifiers, parameters and canonical definitions. Reviewed changes cover historical SDK metadata, the harness policy revision, the workflow step description, the optional desktop reset entry and the new profile default for progress in the conversation. Existing explicit preferences remain in effect. Run `npm run check:contracts` from the root.

## Behavior and limits

| Area | Evidence | What remains out of scope |
| --- | --- | --- |
| History | [Reader and export](../../adapters/storage/history-rs/) use versioned fixtures and compare the historical projection, including document and owner references. | A verified import does not grant permission to resume arbitrary old side effects. |
| Permissions | [Directory rules](../../tests/compatibility/providers/instructions.test.mjs) exercise the source and destination of an exact-byte copy, nested scope, size and identity. | External user home directories must be explicitly trusted. |
| Providers | [Protocol replays](../../tests/compatibility/providers/) verify request shape, streamed responses, models, tools, configuration and refusal paths without sending a paid prompt. | Local replays cannot certify accounts, regions or third-party availability. See [provider prerequisites](../guides/providers-and-models.md). |
| Execution | [Native runtime](../../core/runtime/) holds the user input, tool journal and resume cursor. [Live results](results.md) separate the CLI checks from the formal outcome. | Sim has no mandatory review. Its final answer alone does not establish product correctness. |
| Coordination | [Local integration](../../tests/compatibility/coordination/) checks dispatch, ownership, user replies, transfer and reporting. | A planning request alone proves neither dispatch nor execution. |
| Restoration | [Runtime checks](../../tests/compatibility/runtime/) exercise interrupted, paused, failed and historical runs. | Opening a preview makes no changes. A replay can incur new usage and must be confirmed separately. |
| Desktop | [Desktop checks](../../tests/client/) include startup, service ownership, provider selection, migration preview and Windows packaging. | A development launch cannot qualify a different installer. |

## Windows integration checks

| Check | Observation |
| --- | --- |
| Studio with the original user profile | A paused 23-checkpoint run directed the user to continuation. A completed 22-checkpoint run offered a preview for step 21 covering four files and 21 operations. The Standard rerun exposed 27 checkpoints. Its step 26 preview listed four paths, 46 operations and 18 passing items. No preview launched another model request. |
| [Isolated continuation](../../tests/compatibility/runtime/terminal-continuation.test.mjs) and [replay](../../tests/compatibility/runtime/checkpoints.test.mjs) | Ran through the public API with disposable data, including a service restart, decisions, duplicate requests and stale previews. Changes to permissions or ownership must be rechecked. |
| [Five workspaces](../../tests/compatibility/archives/projects.mjs) | The reference run created 24 files, ran 37 named tests and exercised 51 actions at each of two viewport widths. All 7 requirements passed. Logic tests alone or substituting clicks for requested narrow-screen keys blocked completion. |
| [Seven workspaces](../../tests/compatibility/archives/council.mjs) | The reference run closed 8/8. An unsupported joint citation gave 7/8. Subsequent source revocation invalidated the dependent decision. |

These checks distinguish interface parity, new data and historical data. Reference runs use local responses and real files. They cannot establish behavior for an unavailable sealed project. The [live session table](results.md) lists model calls and unresolved requirements separately.

### What the packaged client restored

`12 paused checkpoints → restart and continue → 13 checkpoints → replay step 2 → 17 checkpoints`

An isolated Studio profile used real file operations and controlled local model replies. After restart the paused run kept its ID and all five recorded attempts. The step 2 preview identified one path and nine operations. Accepting the replay opened a new run linked to the original. The chat showed both runs immediately and again after restart. The original file contents and modification time matched. No old write or approval was repeated. The check exposed a stale run selection in the dialog, which now follows the ID returned by the service.

### Regressions caught by the side-by-side review

| Area | Observable result |
| --- | --- |
| Service status | [Execution support](../architecture/core-service-rust.md#how-studio-discovers-execution-support) now reflects the mounted executor. Local engine tests used a controlled peer. They did not start a container. |
| Files shown under the last reply | The [four view test](../../tests/compatibility/runtime/delivery-lines.test.mjs) retained +3 and −0 after an external one-line edit and restart. The packaged client showed those counts immediately on continuation and did not carry them into a replay. |
| Scope and recovery | A verified recipient no longer supplies a nested target. A real subdirectory constraint survives. Workflow paths and imported restrictions retain their old checks. A generic continuation cannot release a pending restriction. |
| Endpoint selection | The 36-case service run had 35 successes and one failure before provider registration. Windows assigned ports from 1,024 through 15,000, a range that overlaps the [Fetch exclusions](https://fetch.spec.whatwg.org/#port-blocking). The rejected port number was not logged. The targeted managed continuation passed after fixing dynamic listeners. |
| Desktop history | The final profile inspections completed 13 and 18 read-only calls with unchanged data. The two-window expansion check remains above target on this display. See [measurements](stability.md). |

### Counts from different builds

The Rust workspace run recorded 1,921 passes, four failures and 26 opt-in cases. The four failures passed on targeted reruns after correcting validation input, container approval fixtures and pinned workflow handling. The client run recorded 1,812 passes and 74 skipped cases. A separate desktop run passed 46 tests. A previous service compatibility run passed 181 cases. These runs cover different builds and overlapping behavior. They are not a single final-build pass count.

### 28 December · fourth sample on Windows

The two [live attempts](results.md) ran before the evidence and diagnostic fixes. On the rebuilt native runtime `08e15263b63f`, a controlled review of the same Goal files passed 19/19 after adding one independent test. The original 18/19 verdict remained intact. A lost model response stayed unresolved through restart. No provider fallback, checkpoint replay or duplicate submission occurred.

Studio archive `05377dda9f2a` passed seven package checks. Reopening the original records showed 27 Goal checkpoints and nine Sol checkpoints. The Sol work item, workspace conversation and original dispatch were linked in both directions. The [two-window check](stability.md) still missed the 60 ms expansion target on this display.

### 28 December · fifth sample on Windows

The next two [live attempts](results.md#28-december--fifth-sample) used that fourth build. Terra Goal finished with 1/19 items accepted. Sol produced all four files and finished with 18/19. Both runs remained blocked.

Studio archive `65491f0d6680` with native service `40f19f807e23` passed seven package checks. In the rebuilt Windows client, navigating between the two sessions showed 18 Terra checkpoints and 22 Sol checkpoints with matching verdicts. The Sol detail identified the missing dispatch evidence. Opening its sender led to the exact original request and the link on the conclusion led back to the same workspace. No task was resumed. Both controlled offline replays passed 19/19 under the conditions in the [comparison](results.md#what-the-fixes-prove).

## Restore safely

`Chosen checkpoint → impact preview → revalidate current authority and files → continue or start a separate replay`

- A paused run can continue only on a valid cursor. The run and previous effects retain their identity across a service restart. An unknown external outcome is reconciled first.
- A completed historical task can be replayed as a new run. The historical run remains readable. A stale preview, changed workspace, closed objective or exhausted review allowance cannot silently grant new execution.
- Recovery tests use isolated databases and projects. Never confirm a paid historical replay merely to inspect the list. [Recovery instructions](../guides/recovery.md) cover the offline data path.

[Current service](../architecture/core-service-rust.md) · [Load measurements](stability.md) · [Release checklist](../roadmap/core-service-rust-migration.md)

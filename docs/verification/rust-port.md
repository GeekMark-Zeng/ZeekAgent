---
status: current
reviewed: 2026-12-27
---

# Verification record for the native CoreService

[简体中文](rust-port.zh-CN.md) · [Handbook](../README.md) · [Migration criteria](../roadmap/core-service-rust-migration.md) · [Architecture](../architecture/core-service-rust.md)

**The Windows development profile is active on Rust.** The installed application uses a separate profile. The release checks and isolated rehearsals below retain their original scope.

## Release status · 2026-12-27

| Gate | Evidence and next step |
| --- | --- |
| Windows candidate | [Latest package](#current-candidate) · 243 operations match. [History and diffs](#windows-gate) opened in the desktop app. |
| Service load | [Same-host pairs](#paired-gate) · 34.23 s to 4.76 s median. [Restart](#restart-gate) · 400/400 completed. The earlier failed legacy sample is recorded separately. |
| Desktop latency | All 20 orders completed at 32 Hz. Expansion P95 was 62.2 ms, above the 60 ms limit. Details took 62.3 ms, within 100 ms. |
| Four live tasks | [Meeting room](results.md) · The two formal runs stayed open. The second reached 9/14. The two autonomous runs completed in 158.33 and 180.25 s without a formal verdict. |
| External environments | A clean Windows installation, trusted Azure CLI identity, supported live provider paths, and a linked guard with a real Linux engine still need evidence. Apple Foundation and SpendGuard have separate platform requirements. |
| Development data | A fresh cold export of `current-26` passed review and paired activation. Keep both data directories, the original and native runtimes, the guard and the recovery materials during observation. |

### Development cutover · 27 December 2026

The [offline procedure](../guides/recovery.md) preserved all workspace identities, session permissions, model bindings and message links. One interrupted provider probe was archived without dispatch. Its outcome and usage remain unknown. Open HyperAgent objectives require a recovery review. No historical run restarted.

`npm run desktop:dev` reached `service_ready` through the default `core-dev` entry. Studio opened an existing session, checkpoint timeline and file diff. The service could open all retained credential references under the original Windows account. An online OpenAI model refresh succeeded without a generation request. Other providers were checked locally only.

The native service recorded configuration writes and an external operation. The automatic rollback barrier is active. Keep `core-dev.native` and the retired `core-dev` together. During observation, updates to either bound runtime are restricted and new native backups support read-only review. See [cutover and recovery](../guides/recovery.md) before updating.

## A · Baseline and four prototypes

The reference client and service are at `0da4f39`. Commit `916cacd` freezes the [compatibility inventory](../../evals/scenarios/core-service-v1.json) and instruments the load test. Commit `7d84a2b` introduces six Rust modules. The environment used Windows x64, Rust 1.100.0, Python 3.12.16, Electron 45.7.0 and isolated test directories. Of the 909 legacy Python test files, 801 imported product modules directly. File triage is for planning only and supplies no pass rate.

| Check | Demonstrated | Still unproven |
| --- | --- | --- |
| Interfaces | Legacy service, contract and SDK agree on 196 paths and 243 operations. The inventory fingerprints 546 schemas, 42 event types, CLI, IPC and execution contracts. | Per-operation candidate behavior. |
| Recovery | Stop the legacy service after a write, question and accepted answer. Import 19 checkpoints, 82 pending writes and one confirmed write. Rust correlates two interrupts for one question and settles one tool result. Restart and repeated import do not repeat it. | Arbitrary resumptions, pending approval conversion and full migration. |
| Models | Controlled loopback Responses streams exercise concurrent tools, split Unicode, metering, truncation, refusal and conflicting terminal states. Only clean completion produces candidates for validation. | Live availability, billing and full protocol coverage. |
| Isolation | A native Windows container runs an authorized action. Checks cover escapes, loopback denial, revocation, expiry, process-tree cleanup and protection of unknown outcomes. | Permission parity for all tools, cloud identities and handoffs. |
| Writes | A Rust writer thread handles 24 contenders for one conditional update, rollback, snapshots, disconnect, worker failure and slow subscribers. | End-to-end Rust performance at 24 executions. |

The integrated Rust run passed 84 checks covering models (32), policy (13), Windows isolation (17), recovery (14) and writes (8). Cross-review led to fixes for duplicate or incomplete events, overwritten refusals, mismatched message and continuation identities, source path aliases, broken restore markers and stalled subscribers. Commit `edec382` separately fixed legacy Anthropic schema conversion while preserving local validation. Its transport test used controlled responses.

### Legacy workload at 24 executions

The initial and diagnostic runs both reached 120 seconds. Two browser orders lacked the paired process launcher in the diagnostic run, while the other 26 succeeded. The [load entry](../../evals/runners/load.mjs) now checks prerequisites and the test fails immediately on terminal run failures. Restoring the matching runtime yielded a successful 40.47-second check before three consecutive runs with the complete instrumentation.

| Run | Elapsed | App queue P95 | App write gate total | Business transaction P95 | Claim P95 | Peak working set | After release |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 39.31 s | 774.53 ms | 35.65 s | 47.77 ms | 1051.01 ms | 389.29 MiB | 343.00 MiB |
| 2 | 36.57 s | 633.73 ms | 33.03 s | 42.65 ms | 1109.50 ms | 400.16 MiB | 342.78 MiB |
| 3 | 36.66 s | 746.91 ms | 33.22 s | 41.04 ms | 847.38 ms | 403.38 MiB | 340.73 MiB |

Each run used two goals of 14 orders each, reached 24 execution slots and 10 model slots and made 142 local requests. All 84/84 orders passed with independent closure and a unique notification per goal. Business and process deadlines remained 120/200 seconds. The application gate includes checkout and can release before bulk commits. Business transactions span successful `BEGIN IMMEDIATE` to commit acknowledgement and exclude independent checkpoint writes. The intervals overlap and cannot be summed.

### Reproduction and rollback

Use Windows native isolation, the project Node installation, a locked Python test environment and the [desktop runtime](../guides/studio-development.md). Legacy fixtures and comparisons need the old toolchain. Run in fresh test directories with external models disabled.

~~~powershell
.\.venv\Scripts\python.exe -m tooling.rust_inventory
.\.venv\Scripts\python.exe -m tooling.rust_inventory --checklist
npm run eval:load
cargo test --locked -p zeekagent-storage --test writer
cargo test --locked -p zeekagent-history --features legacy-fixtures
cargo test --locked -p zeekagent-sandbox -p zeekagent-security -p zeekagent-models
~~~

Stop candidate entry points and verify process cleanup. Preserve unresolved operations and failure material. The incumbent keeps its original directory. Never promote a prototype database or overwrite later writes with a stale backup.

## B · Native service and storage

At `b11e448` the Windows supervisor, server and CLI use native binaries. The supervisor checks its child, loopback endpoint and nonce. A profile has one writer and up to eight readers. Transactions bind request identities, responses and events. A lost notice can be recovered from the durable stream. An expired cursor returns HTTP 410 and a snapshot link. The profile refuses a legacy database or an incompatible schema. Stop the candidate to release ownership. A standalone external service remains independent of a client exit.

The [HTTP comparison](../../tests/compatibility/test_native_http.py) passed 11 cases including artifacts, workspace registration, replay after a path disappears, settings and events. Isolated integration passed 82 checks across HTTP (16), conversations (38), storage isolation (6), writer (8) and supervisor (14). Repairs covered shutdown with active readers, inconsistent settings events, URL normalization, profile aliases, missing resource ownership and event scope. All 31 registered method, path and operation ID triples matched the 243-operation reference. This measures registration. Complete behavior, crash testing and remaining routes are tracked separately. Sending a message at this point persists a queued run. The execution engine is a later dependency.

| 481 messages, pages of 50 | Legacy first page P50 / P95 | Rust release first page P50 / P95 | Legacy / Rust full traversal |
| --- | ---: | ---: | ---: |
| History | 11.16 / 18.08 ms | 1.20 / 1.54 ms | 40.38 / 14.21 ms |
| Search | 39.22 / 51.25 ms | 4.30 / 6.78 ms | 55.74 / 40.94 ms |

Each first-page sample has 24 serial observations. Complete pagination covers ten pages. These isolated reads exclude Studio painting and concurrent workers. They cannot substitute for the 24-execution workload. Use `cargo build --locked -p zeekagent-server -p zeekagent`, then run the HTTP comparison with pytest. Use `zeekagent-server --surface` to inspect registered operations. Keep external models disabled.

## C · Model protocols and credentials

The [adapter inventory](../../adapters/models/native/compatibility.csv) tracks 86 protocol combinations across 83 integrations. At `e1e56ec`, 131 offline checks exercised controlled requests, stream fragments, tool arguments, failures and usage across 84 combinations. Kinetica, Contextual and RunPod have dedicated request or response handling. Apple Foundation and SpendGuard remain outside Windows coverage. Cloud identities and live providers require separate verification. A controlled response cannot establish live account connectivity.

Provider edits are revisioned. Credentials are scoped by instance and data directory. The Windows vault passed eight isolation and two OS checks. Workers recheck live authority before acting. Revocation after a response preserves usage while preventing the proposed action. If a transport interruption leaves the outcome uncertain, the operation stays protected against replay.

## D · Controlled execution

| Boundary | Windows checks |
| --- | --- |
| Files and commands | `6890c7e` resolves a file replacement conflict with the broker's own parent handle. `9f23c12` blocks tool reads and command writes to protected `.zeek` content while retaining normal file writes. Tests cover directory swaps, hard links, revocation and process tree cleanup. |
| Browser | 24 contract and lease checks, four private HTTP checks and three real Electron worker checks. The host requires service pairing. Cancellation and crash handling check the actual process tree and retain unresolved steps. |
| Effects | Record ownership before writes or process launch. Keep each receipt, output artifact and file change bound to its run. Hold affected resources until missing receipts can be reconciled. |

## E · Single-agent execution

The native scheduler claims work by session with a separate model concurrency limit. Stored messages are independent of the bounded model view. Only completed proposals with valid arguments can run. On restart, the persisted cursor identifies unfinished steps and the host rechecks model, skill and tool permissions. Uploads with identical names stay isolated by session.

At `a240865`, 30 process-level checks covered sessions, working copies, files, model jobs and restarts. Fixes cover independent title accounting, continuation after an answer and historical diffs bound to the correct working copy. Further configuration checks comprise eight resource tests, four selection and revocation tests, six session admission cases and one HTTP regression.

## F · Evidence and independent review

- The [read-only Goal case](../../tests/compatibility/test_native_acceptance.py) runs in an independent service process. Developer and reviewer each read the source. The service locates the citation at `policy.md:2` using the observed bytes. The decision and metering for four controlled requests survive restart. Skipping the reviewer's read or quoting text absent from the file blocks delivery.
- The [named benchmark](../../tests/compatibility/test_native_process.py) runs in Windows isolation. With unchanged inputs and environment, a timeout-only change that still admits the measured duration returns the original process ID. No second process starts. Missing exceptional-path checks still block verification.
- A historical sample supplied 19 manifests, seven executions, 14 outputs and five file revisions. Evidence coverage was 17/17, 16/17 and 17/19 for the respective versions. The earlier unresolved 11/19 decision remained unresolved. Removing launch evidence reduced the first group to 11/17. Diagnostic coverage does not rewrite the original verdict.
- The [browser replay](../../tests/compatibility/test_native_verification_browser.py) used an isolated Electron host with two sealed P4 builds on desktop and narrow screens, including touch and recovery, plus LumenBoard labels and horizontal overflow. This exercises the browser and evaluator independently of live model development.

Build with `cargo build --locked -p zeekagent-server` and set `ZEEK_NATIVE_HTTP=1` for the [compatibility tests](../../tests/compatibility). Set `ZEEK_NATIVE_WINDOWS=1` separately for real Windows commands on a host that supports the isolation backend. Tests use separate directories without reading daily provider credentials.

Steering during review previously forced recovery. The superseded review now closes and the same task receives both requirements for a fresh independent read. A confirmed model truncation leaves evidence blocked. An uncertain request still requires reconciliation. A separate regression withdraws permission between command exit and settlement. Exit status and change snapshots remain recorded while output, launch references and future sensitive fields stay hidden from the model.

### MCP and standard delegation

Local HTTP tests exercised tool discovery, approval, revocation and a single real invocation. A controlled Node process on Windows separately verified bidirectional standard I/O, denied writes under read-only scope and process exit on disconnect. Connection approval is distinct from tool approval. Catalog, credential or session changes require a fresh authority check. External OAuth providers remain unverified.

With one main execution slot, two child tasks reached a test barrier concurrently and read only their assigned files. Child writes stay in a private directory until the parent confirms source bytes, destination bytes, revision and operation identity. Revocation, parent restrictions, missing receipts and unconfirmed candidates cannot create a verified delivery. Protocols lacking forced tool choice originally failed before the first write. The adapter now accepts automatic tool choice and still requires one verifiable scope decision. The HTTP regressions for creating an empty project and rejecting an intervening edit both passed.

### Offline conversion and recovery rehearsal

The [exporter](../../tooling/migration/profile_export.py) operates on isolated copies from `current-10` through `current-26`. The 25 export checks and 12 [cross-runtime cases](../../tooling/migration/native/tests/handoff.rs) cover every revision, answered questions, paused work, pending approvals and uncertain effects. Historical diffs still use sealed bytes after the workspace changes. Activation requires the reviewed digest and excludes unresolved effects.

Cold backup and recovery passed five isolated checks, with three additional credential-binding checks. Restore rotates the database identity. Damaged archives and incorrect keys cannot replace live data. All rehearsals used disposable profiles. Daily storage remains on the original service.

## G · Workspace and coordination execution

### Runtime, storage and delivery

A single isolated build passed 85 runtime, protocol and policy tests and 264 storage tests. One case initially failed because the isolated verification directory lacked the Windows executor. After staging the repository executable and checking its digest, the host rerun passed. The counts exclude three child processes spawned by workflow tests. Clippy checked all Rust workspace targets with warnings treated as errors.

| Operation | Reproduction and verification |
| --- | --- |
| [Clear context](../../tests/compatibility/test_native_context.py) | Clear after dispatch. A late response stays with the original turn. The observed request remains accessible in history and the next request excludes the response. Deleting a recalled memory also prevents publishing a stale reply. |
| [Dispatch and retry](../../tests/compatibility/test_native_coordination.py) | One transaction links a managed assignment, session, user message, permission ceiling and run. An explicit read-only request narrows a writable default. Retry replaces only the current run and leaves the earlier report bound to its original execution. |
| Formal verification | Use the verifier’s source-to-observation mapping for both a standard submission with no model-supplied identifier and a Goal reviewer’s own reads. An unmatched quote remains blocked. Each valid closure has one final notification after restart. Stage and final notices add no model requests. |
| Workflows and tools | Branches, types, approval and recovery are checked against the frozen version. A generated workflow remains a draft. Negative tests cover revocations, another assignment’s private results, invented file references and duplicate approvals. |

These checks used local scripted responses, real SQLite and independent service processes. External model quality, cross-workspace handoffs and desktop cutover have separate acceptance criteria.

## B / F / G · Dispatch and browser evidence under contention

[The paired candidate workload](../../tests/benchmarks/test_native_saturation.py) reuses the original barriers, deadlines, projects, Chromium work and acceptance checks. Only the loopback protocol translates the current scope decision and model message layout. These are development measurements on one Windows host. The release comparison requires three alternating pairs.

| Candidate round | Verified | Elapsed | Writer wait P95 | Claim P95 | Peak service / sampled tree |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial replay | 26/28 | Business timeout | — | — | — |
| Verified browser binding | 28/28 | 6.68 s | 141.20 ms | 423.58 ms | 102.29 / 1691.84 MiB |
| Fair priority for ready work | 28/28 | 5.84 s | 135.82 ms | 49.39 ms | 100.38 / 1690.73 MiB |

The first two browser results lacked a link from the assertion to its original passage. [The verifier](../../core/verification/native/tests/verifier/browser_claims.rs) only infers a missing scenario when one issued requirement, one authenticated successful assertion and the source agree. Both successful runs reached 24 active runs and 10 model slots, received 142 local requests and closed two separate goals. The four slowest items had waited at three queue boundaries for up to 458 ms combined. [One bounded writer](../../adapters/storage/native/src/writer.rs) now prioritizes cancellation and revocation, then readiness, with capped bursts and FIFO within each class. Every transition still checks current authority inside its own transaction.

## G · Current authority, independent checks and recovery

| Boundary | Observable behavior |
| --- | --- |
| [Work order changes](../../tests/compatibility/test_native_task_controls.py) | A manual model change does not replay a request with an unknown outcome. Reconciliation and an explicit replacement retain the original session and constraints. Stopping, detaching or retiring an owner cannot revive it. |
| [Planning](../../core/coordination/native/tests/plan.rs) | A common local check can bind once to the exact original passage and still require every named recipient’s evidence. Overlapping quotes, hidden recipients and ambiguous joint work cannot grant a new mandate. A restored joint requirement still needs a joint receipt. |
| [Context](../../tests/compatibility/test_native_hyper_context.py) | Clearing a goal invalidates an in-flight draft. The old completion cannot publish into the new context. |
| [Capabilities](../../adapters/storage/native/src/effects) | Tool, process, browser, Git and network results retain their owners. Session, run, effect, approval and generation checks still apply when an operation completes late. |

The isolated Windows build passed strict Clippy for every target. Of 688 Rust checks in the affected packages, 686 passed initially. Two HTTP fixtures used the pre-install settings version after adding a provider. Both passed on a targeted rerun with the current ETag. The service still rejects stale versions. Four interactive Electron cases are outside this count. The two-round controlled restart-workload smoke test completed 20/20 items. A 429 before admission may retry after releasing the model slot. An ambiguous timeout may not. This is an intermediate build, not a production cutover.

## G · Coordination and original authority

The native [operation list](../../adapters/api/native/src/lib.rs) now contains all 243 operations on the 196 original paths. The provider extension removes an SDK prerequisite from seven native protocol branches. Historical references still validate. The [inventory comparison](../../tooling/rust_inventory.py) reconstructs the original provider schema and checks the frozen digest before accepting this difference. An operation count alone cannot prove behavioral parity.

| Scenario | Result on Windows |
| --- | --- |
| [Five turns](../../tests/compatibility/test_native_dialogue.py) | Chat, delegation, explicit follow-up to the finished job, clarification and a separate Goal task. The follow-up kept the original owner and new settings applied only to the new goal. |
| [Selected development](../../tests/compatibility/test_native_adoption.py) | Both a completed selection and an active private run retained their permission ceiling. A changed source was refused. The active worker finished its prior operation. Its verified checkpoint became the parent of a new generation, with one final notification and no false pause. |
| [Directory registration](../../tests/compatibility/test_native_workspace_registration.py) | Twelve cases cover original text, base paths, replacement, denied creation, project placement, restart and idempotent receipts. A directory command creates no development session. |
| [Cross-workspace handoff](../../tests/compatibility/test_native_handoffs_browser.py) | Isolated Electron and a WSGI application running in a project interpreter reopened the same record. A changed identifier, revoked source or partial predecessor read could not establish a valid handoff. |
| [Seven workspaces](../../tests/compatibility/test_native_release_council.py) | Seven independent local checks and a cited joint decision completed in the controlled replay. A stale local source invalidated the combined decision. |

The fixed integration snapshot passed strict Clippy across all targets and 676 Rust checks in the affected packages. Four interactive Electron cases are tracked separately. Model responses here came from controlled local endpoints.

## H · Cold profile rehearsal

The first complete review of a stopped `current-26` copy took 852.204 seconds, peaking at 170,934,272 bytes. Repeating the import took 279.567 seconds. An independent profile check took 261.776 seconds. The archive contains 61 workspaces, 174 sessions, 244 runs and 24,616 messages. Only 6 workspaces, 34 sessions, 66 runs, 4,108 messages and 631 retained checkpoints were visible. All 725 missing predecessors had matching signed retention boundaries. The rehearsal did not activate the database.

Review identified an interrupted provider test, historical delegation contracts, outstanding write reservations and managed message restrictions. These require separate reconciliation. A provider test without a receipt stays unconfirmed. An old grant or a matching directory name alone cannot authorize new work.

### Reconciliation and delivery replay

A second conversion took 918.322 seconds and peaked at 168,116,224 bytes. Reconstructing the original instructions, data scopes and outstanding leases reduced four classes of review holds to the interrupted provider test alone. Archiving a probe preserves its unknown result. It cannot authorize a retry. The transfer still targets a stopped copy.

| Case | Observation |
| --- | --- |
| [Managed replay](../../tooling/migration/native/tests/handoff/replay.rs) | A confirmed replay of completed work issued a fresh mandate with the original read-only ceiling. Pending review blocked execution. Input equality survived serializer whitespace or object key order, while all values and original passages remained significant. |
| [Directory registration](../../tests/compatibility/test_native_workspace_registration.py) | A worker could finish before planning and leave a valid request awaiting directory selection. The planner now consumes the original receipt bound to that exact directory. Replacement and revocation prevent dispatch. Registering a file reports `not_directory` and leaves the file intact. |
| [Five projects](../../tests/compatibility/test_native_batch_projects.py) | The 1,162-character request and 24 sealed files were verified by digest. The native tools reconstructed the projects in empty directories. The first incomplete browser sequence correctly prevented closure. After the missing click was added, two 52-step Chromium routes and the project commands supported 7/7 requirements. Archiving one workspace retained four results, invalidated two and reopened joint review. The 53 local protocol requests included no extra inference for progress messages. |

The frozen follow-up passed 573 checks across storage, sandbox, coordination and migration plus strict workspace Clippy. Two additional managed replay cases used the original framework in an isolated fixture.

## I · Candidate packaging

The Windows directory includes six native executables, the pinned Windows broker and the browser SDK. Archive integrity, the packaged file inventory, Electron fuses and the CLI restart check passed. Only System32 was on the test service's PATH. The host still has project toolchains installed. This run does not establish clean-machine or user-profile cutover readiness.

### Keeping file names out of execution intent

The original saturation runner creates a directory named `run`. A literal path containing that word incorrectly required an executed assertion for 26 inspections. The reverse error was possible with a directory named `read-only`. The intent check now excludes path tokens while preserving the exact original text, evidence, changed-file and process checks. The first debug retest still launched the old release executable and repeated the failure.

After checking the release executable (SHA-256 prefix `199b146a44c3`), the same directory and timing gates reached 28/28 with 24 executions, ten model slots and 142 controlled requests in 7.40 s. The claim and writer queue P95 values were 90.79 ms and 170.73 ms. This was a regression run, separate from the alternating final comparison.

### Standalone service, recovery and release checks

- The standalone process again applies explicit data roots, local host and origin choices, document limits, the fallback model and disabled harness features. Owned launch ignores ambient standalone overrides. A nine-step scripted task received one transient usage observation after eight calls. It added no generation or stored user message.
- A confirmed replay now distinguishes private instructions from a later managed assignment. A checkpoint from before adoption cannot borrow the newer grant. Two follow-ups replay once each through the last checkpoint. An earlier checkpoint includes only the first.
- [Read-only inspection](../../adapters/api/native/src/inspection.rs) verifies the reviewed import before it opens a loopback port. It has no scheduler, credential route or control operations. The first Studio connection made 14 requests outside this subset. They were denied. UI verification is separate.
- The profile binding keeps the old source paired to an independently verified sibling. Initial offline handover tests covered an absent or replaced root, interruption, stale program identity, rollback and upgrade after observation. The old database and its backup remained unchanged.

### Storage cost on the same stopped data

| Candidate | Database bytes | SQLite quick check | Foreign keys |
| --- | ---: | ---: | ---: |
| Original projection | 13,418,672,128 | 190.158 s | 108.885 s |
| Chunked historical stream keys | 8,234,536,960 | 8.276 s | 45.822 s |
| Narrow parent index and ordered ownership | 8,108,007,424 | 10.908 s | 3.041 s |

The last projection retained all 8,892,661 historical stream keys, the full manifest and the same visibility boundaries. Conversion took 783.632 s with a 168,620,032-byte peak working set. The last pair of SQL checks took 18.597 s on a separate native host run. The table measures the SQLite portion only. Neither import time nor full offline verification is an application startup measurement.

The 8.23 GB copy passed a read-only walk through 6 visible workspaces, 34 sessions, 4,108 messages, 66 runs, 631 checkpoints, 396 checkpoint paths and 2,350 evidence entries. Out of 98 changed files, 97 had readable diffs. The last had always been stored as metadata only.

### Large historical sessions

A zero-overlap comparison previously exhausted the two-second limit. The bounded sparse comparison now shows both ends of the 80,000-line diff. Reopening unchanged content reuses only a document from the same validated scope. Replacing the file invalidates that entry. The original two-window workload reached 20/20 with 481 messages and 24 trusted clicks. Two initial runs measured panel P95 at 65.6 and 65.4 ms, above the 60 ms target. Detail P95 was 65.6 and 65.5 ms. The 32 Hz environment measured 32.7 ms between idle frames. The original two-frame check is retained.

### Exact assertion references and the review profile

A native review now offers short keys for authenticated assertions. The key covers the action, run generation, actor, input snapshot, environment and result. An ambiguous name, changed receipt or later failure cannot supply a missing field. A mismatched browser requirement invalidates the receipt even with an explicit step. Disabling automatic binding removes shorthand from tool discovery and review. The persisted report still uses the complete schema.

On the five frozen projects the first shortened submission incorrectly omitted the supporting test process for three LumenBoard observations. The browser did not consume the test files, so the read check blocked the submission. Keeping that process where the assertion alone did not cover all declared dependencies restored 7/7. A second run after tightening browser matching also passed. Both used the existing eight local executions, including two 52-step browser checks. No paid inference or product edits were involved.

Historical import into the same stopped candidate repeated in 199.868 s at a 102,166,528-byte peak. The receipt, original event position and count of uncertain effects did not change. Directly opening the physical Studio sibling now checks the old owner as well. A managed continuation with a missing original agent binding stopped before a new run or provider request.

### Minimal-mode compatibility

The service originally rejected a visible file revision, supplied no input counterexamples and offered no quick or benchmark groups. A second run found an absent JSON key while building the tool schema. Four Windows API cases now cover an actual edit, transient examples, selecting the two real test groups with one measurement reuse, and rejection of a same-name import package before launch. A passing process cannot be credited to the shadowed file.

The context projector only augments successful file observations within the current visible request. The selected binding is checked against the original proposal and the current frozen source when restored. Analysis excludes overly complex source, never runs project code and cannot satisfy verification. The service never offers Python test groups on a Node-only host. Five Windows sandbox cases checked the single-file Node selection, including Windows execution without an installed system toolchain in the probe. This did not test a separate clean Windows installation.

### Model choices, questions and history

| Change | Evidence | Remaining boundary |
| --- | --- | --- |
| Provider selection | A saved provider with a space in its name returned HTTP 503. Thirteen local service cases and 87 Studio tests now cover encoded names, nested model IDs, ambiguous aliases and workspace overrides. | The model ID stays literal. A disabled local provider still shadows the global provider. |
| Reasoning and retries | One-session reasoning choices survived selection and reload. Twenty-one focused tests checked confirmed rate limiting and fallback behavior. | Only an explicitly configured model in the authorized scope is eligible after a confirmed 429. An unknown outcome or a partially streamed response cannot trigger it. |
| Questions | A restart lost answer choices and accepted invalid input. Six service checks and seven Studio cases covered the saved schema, single bounded text replies and repeat submissions. | Restoring a question does not grant a new file, attachment or agent capability. |
| Recovery | Tests covered restoring an inactive native sibling, the original source seal, stopping a stale writer and refusing new authority after a historical resume. | A restored profile stays inactive until checked. The daily profile has not been switched. |

Azure CLI sign-in is retained in settings with an explicit restriction. The candidate cannot yet authenticate the executable and its dependent code as a single trusted installation. No identity was silently substituted. A real Azure CLI identity and a clean Windows host remain open checks.

### Checks before delivery and comparison of test revisions

- An interrupted review could reuse the previous input or the wrong manifest. Five storage regressions now fence a new generation, an input-only revision, a narrower grant, a different workspace and an unrelated after-image. Six Windows runs additionally checked creation history, missing roots and exactly what counts as a recorded read.
- Three Windows cases confirmed that a missing observation after a rejected input can return to the developer once, even across a restored checkpoint. An existing observation or disabled automatic checks skip this step. The readiness check did not call a model or consume a repair.
- An edited test originally passed with no account of the previous assertion. Ten verifier cases and four Windows HTTP cases checked the [binding and comparison](../architecture/verification.md). Changing the original digest invalidates a binding. Referring twice to an obligation, citing an unexecuted replacement or claiming a removed input blocks acceptance. Editing authority alone did not disclose historical text.

The service uses the original application and Windows process broker with a controlled model endpoint for these tests. These measurements contain no paid output.

### Late responses, historical settings and API compatibility

- [HTTP entry checks](../../tests/compatibility/test_native_api_entries.py) initially found 31 differences. Six used a disabled executor and 22 checked invalid arguments before missing session or workspace ownership. The remaining cases covered uploads, model reasoning and provider metadata validators. After correction all 243 empty-profile checks matched. Each exercises a single entry condition. Successful work and recovery have separate fixtures.
- Five isolated legacy transfers exercised export, import and activation with historical attachments, screenshots and output downloads. Nine intake cases checked old snapshots, paused workspaces and ambiguous projections. If an older bundle lacks required evidence, activation stays blocked. No daily directory changed.
- A rapid disable and re-enable could publish a late plan or lose work waiting to start. Four controlled cases now keep the original job and context. Both confirmed generations were metered, but only one order was created. An interrupted request with unknown outcome stayed in recovery after one attempt. Four pinned-model cases, two old-profile transfers and three Studio selection checks also passed.
- A local FastMCP service and eight HTTP cases covered protocol negotiation, invalid versions, restart and disconnect. Only discovery can fall back to an older handshake. Invocation and follow-up inputs keep the agreed version. A read-only stdio run rejected a write inside the Windows isolation boundary. Optional extensions and public third-party endpoints were not tested.

These checks used controlled endpoints. No live model calls were made.

### Coordination, profile changes and private tool outputs

- Restoring a conversational plan now creates its input and its first receipt together. In a frozen build 19 API cases passed. A follow-up stayed on the existing goal, a new request created one goal, and a revoked preference could not reach a replacement model. A direct plan affected by a correction still retains the original usage receipt. A changed route, a stopped goal and an unknown outcome each suppressed a second request.
- Native CLI paging returned 51 workspaces and 51 forked sessions as 50 plus one. Inserting another workspace between pages did not change the pinned result. Provider checks now reject ambiguous encoded names for embedding requests as well as chat. Changing scope cannot redirect an agent, unresolved delegation or wrapper to another provider with the same name.
- Three [Responses tests](../../tests/compatibility/test_native_responses.py) used synthetic SSE on local HTTP. A developer and an independent Goal reviewer each read the source. The formal report cited line 2. The four execution requests accounted for 4,228 total tokens including 4,096 reported as cache reads. An incomplete response returned a whole tool item but caused no write. The provider probe used `text.format` for its schema, consistent with the [OpenAI format guide](https://developers.openai.com/api/docs/guides/structured-outputs/). No provider default was forced into the request. These counts test accounting only.

### Review, recovery and service isolation · 2026-12-26

| Boundary | Exercise and observation |
| --- | --- |
| Historical activation | All 17 sources from `current-10` through `current-26` passed paired activation and reopening. Across 133 distinct handoff cases, an imported profile could not activate without its verified pair. Missing credentials blocked preparation before retiring the source. Recovery rechecked the original guard, executables and bindings. A new write, uncertain effect or changed backup still blocks rollback. |
| Scope after restoration | New projects outside reserved paths registered successfully. Tests rejected overlaps with the active, paired and retired profiles, cold backup, Studio data, connection settings and related Git metadata. An unanswered input and an already received answer retained only the write reservations tied to a confirmed effect. |
| Delivery history | Ten API cases covered retries, archival and repeated inspections. A retry replaces the current receipt. The historical link remains readable only for the same live workspace, session, turn, authenticated task and original mandate. It carries `evidence_stale` and supplies no acceptance evidence. Archival removes both links. |
| Structured replies | The coordinator accepts a declared result channel without exposing executable tools. One missing-plan correction requires an explicit delegation and a completed original response. A revoked model, unknown outcome or unrelated command cannot trigger that correction. Three sealed release checks passed against loopback models. |
| Decision reviews | Thirty decision and assignment cases covered references, queued reports, dependency updates, revoked access and isolation. A factual progress message never schedules a review. A decision request needs an authorized current snapshot. Only unclaimed, unattempted reviews with the same scope can merge. |
| Memory | 22 distinct extraction cases and three original service checks covered text, schema and result-only tool responses. Before delivery the worker rechecks the source and provider binding. Only an unsent segment with matching authority can be reconsidered after a temporary failure. |
| Live events | Context estimates and measured usage share one observation. Public tool aliases and attempt IDs survive a cursor reconnect. In a Windows run, 8 MiB of output used 128 artifact ranges and 39,274 bytes of SQLite event payload, excluding indexes and WAL. The service releases text only after authorization and settlement, with a fresh check on replay. Invalid UTF-8 is displayable but cannot establish exact text evidence. |
| Approval edits | Six [edit scenarios](../../tests/compatibility/test_native_approval_edits.py) and 36 MCP regressions passed. Two edits dispatched just the last explicitly approved arguments. Restart retained the interrupted operation and a reconciled result was not resent. Approval does not establish verification. |
| MCP sessions | An approved global tool can be discovered in another authorized session. It still needs a new connection decision followed by separate approval for the actual invocation. Seven startup checks covered recovery and one-time approval. An interrupted request can be reconciled after cancellation without restarting the service. |
| Standalone package | [The portable exercise](../../tooling/development/portable-service.mjs) ran with the distributed Node executable, a temporary profile and only System32 on the search path. Two starts covered five sessions, an approved read, a denial, independent verification, Markdown export and a pending answer. The development host has other software installed. A clean machine is a separate release check. |

The checks above used local fixtures. The original user profile has not been activated in Rust. Interactive inspection, external model comparisons and final sign-off are recorded separately.

### Commands, approvals and continuity · 2026-12-26

- [Local file access](../../tests/compatibility/test_native_external_files.py) covered 36 HTTP cases and four interrupted operations. The exact target, caller and file version are checked again. Approved external files cannot serve as workspace verification evidence. Reconciliation can return a confirmed receipt without repeating the write.
- [Shell scope](../../tests/compatibility/test_native_shell_scope.py) covered 11 Windows cases. A literal command stays inside the process container unless the main task requests a separate host authorization or selects an eligible external directory. Replacing a directory or reducing permissions invalidates an existing decision. An edit requires a new decision. A test checks the registered Node process's actual exit and output with a private environment variable withheld. The compact alias accepts only direct arguments. The desktop warning was verified with both receipt formats.
- [Owner reassignment](../../tests/compatibility/test_native_review_continuation.py) was exercised with 12 controlled continuations, including revoked sources, changed permission, pause and restart. An independent check uses a new read-only turn, each transferred duty exactly once. A retained result must still belong to the unchanged source and working copy. Asking for progress and then following up no longer collides with the inquiry revision.
- [History continuation](../../tests/compatibility/rust_history/test_session_context.py) imported both automatic and manual summaries from an isolated legacy session. The service reopened each without generating another summary. Cleared passages, different goals and mismatched provider bindings are excluded from future coordination inputs.

### Isolated commands and ownership · 2026-12-26

[Isolated command replay](../../apps/server/src/runtime/workspace/tests/container_commands.rs) uses the Windows service, the real approval and snapshot code and an in-memory Linux Engine peer. The separate [writeback checks](../../apps/server/src/runtime/workspace/tests/container_outputs.rs) cover known nonzero exits, changed input, revoked profile settings and unconfirmed outputs. Six command-schema cases and 30 adapter tests passed. A real Linux Engine and a linked Linux guard remain unverified. See the [image and command requirements](../guides/mcp-container.md).

| Regression | Confirmation |
| --- | --- |
| A new container branch exhausted an ordinary worker stack | Ten of 16 combined local HTTP tests initially failed. A worker stack overflow reproduced on a host command. Allocating the container futures separately fixed all ten on the unchanged stack and timeouts. |
| Approval drift | Replacing the inputs or revoking the issued grant while retaining another grant used to start the command. Both requests now stop. An unchanged one-time approval and a matching session grant still work. Read-only actors do not contact the engine. |
| Lost command result | A user note previously allowed closing the process without confirming removal. Reclamation checks exact ownership, records removal only once and keeps the original result unknown. Renamed or reused environments are left alone. A withdrawn permit hides output without turning an ambiguous publication into an ordinary failure. |
| Write ownership | [Seven host reservation cases](../../tests/compatibility/test_native_host_reservations.py) exercise parent, child and sibling roots, external directory registration and reverse ordering. Disjoint directories remain usable. The writer checks the actual development owner again at the effect boundary. |

### History and transport · 2026-12-26

- [Business records across revisions](../../tests/compatibility/rust_history/test_business_revisions.py) passed for all 17 layouts from `current-10` to `current-26`. The original service produced the business records. Fixtures reproduced the historical tables, indices, checkpoint formats and settings. The real maintenance path processed 544 underlying checkpoints and 2,346 graph writes. Each profile retained its original edit, receipt, assessment and both sides of the Diff. A new turn referenced its own session without repeating the edit. These checks use reconstructed historical layouts. Individual historical application installers were not run.
- [Export and transfer](../../adapters/storage/native/tests/execution_runs/exports.rs) passed 13 checks. A fork exports only authorized frozen content. An older block without a referenced artifact renders as unavailable. No remote sharing was used.
- [Model streams](../../adapters/models/native/tests/provider_streams.rs) reproduced missing Google reasoning output and Anthropic cached input in native totals. The native adapter accounts for cumulative frames once and leaves inconsistent totals unknown. The first 23 cases passed with synthetic local events.
- [Event delivery](../../adapters/api/native/src/stream/tests.rs) now bounds stalled socket writes at 15 seconds. Five I/O cases, including a blocked loopback socket with a shorter test-only deadline, and six HTTP checks passed. The profile can reopen after shutdown while the stalled client remains alive.
- [Updated guidance](../guides/recovery.md) covers explicit repair after the first native write. Nine replacement tasks and three cutover controls exercised the maintenance journal. A lost reply can be reconciled with the original request. A replacement cannot erase unresolved effects or reopen the rejected writer.

### Full runtime pairing on Windows · 2026-12-26

The offline drill bound the retained 22,162-file Python bundle and a 527-file native runtime to a disposable stopped profile. Each run imported a new copy, verified both programs and their manifests, activated the pair without starting a writer, and rolled it back. The source and independent backup stayed byte-identical. Windows now holds each verified ancestor directory across the inventory and commit. Every leaf still gets a separate path, link, length and digest check.

| Operation | Before | Pinned directories | Packaged migration tool |
| --- | ---: | ---: | ---: |
| Prepare | 21.080 s | 6.122 s | 6.238 s |
| Verify | 7.912 s | 5.656 s | 5.843 s |
| Activate | 8.350 s | 2.626 s | 5.001 s |
| Roll back | 9.004 s | 4.488 s | 5.628 s |

These are individual observations with different cache and build activity. The third run used a rebuilt package. Eleven configuration checks passed. Twenty of 21 handoff checks passed initially. One old-framework fixture timed out before running the native check and passed alone with the original timeouts.

### Review, recovery and desktop protocol · 2026-12-26

- [Repeated reads and submissions](../../tests/compatibility/test_native_review_refresh.py) preserve a verdict only under the same assignment, permissions, subject, current evidence and admitted review lineage. A failed check or changed observation remains actionable. All 14 HTTP cases and 7 [closing review cases](../../tests/compatibility/test_native_review_closure.py) passed. A Windows debug stack overflow during independent tools was fixed by separating nested futures while retaining cancellation.
- Restored work requires an unbroken chain of retired owners. The 38 recovery checks passed. A second directory listing now rejects a component introduced during bundle hashing before the source is retired. This check cannot freeze future additions after the last enumeration.
- The packaged service passed 21 of 23 desktop protocol cases on the first run. Two inspection fixtures had disabled verification and returned a canned response. With real file reads and exact citations on the normal pipeline, all five cases sharing that fixture passed. This run used a loopback model and did not test foreground interaction.

### Registration, updates and workflow reviews · 2026-12-26

- **Source requirements.** The [18 intake and replay cases](../../tests/compatibility/test_native_intent_gate.py) include explicit edits without tool calls, topic questions, path names, later instructions and execution before replay. File reads still require evidence, even where the older framework allowed a simple read to close without review.
- **Workflow agents.** [16 service tests](../../tests/compatibility/test_native_workflow_acceptance.py) exercised scoped writes, disabled checks, missing scope, interruption, fabricated quotes, edits during review and resuming an approved step. A node publishes its JSON only after its own required checks. These receipts do not grant a general acceptance decision for the parent.
- **Recovery programs.** A different Studio profile could replace programs during observation. The replacement checks now include all retained versions. Seven Rust regressions covered shared owners, a failed second reservation, cleanup and alternate installation layouts. One cross-process test rejected a registration while the installer held the update barrier, then completed registration and rollback. Two history tests first rejected Cargo hard links. All five selected handoffs passed using independent copies, without relaxing identity checks.
- **Windows installer.** The [silent probes](../../tests/client/nsis-runtime.test.mjs) compile the NSIS hooks and read synthetic registrations instead of writing the registry. All 12 passed, including the legacy uninstaller fallback, the per-machine upgrade path and private directories under an installation. They do not install the application or prove a clean-machine upgrade.

### Repeated migration, workflow results and standalone programs · 2026-12-26

- **Cutover and rollback.** The source cursor comes from the legacy log, with a separate projection position. A fresh migration after rollback recorded source position 40 and projection position 41. Older receipts without a known source cursor keep that distinction. Explicit archival requires a verified new cold package and preserves the previous retired profile by digest. A rehearsal after new work on the original generation retained both copies.
- **Workflows.** [Delegation](../../tests/compatibility/test_native_workflow_delegation.py) is limited to the active node, its grants and available capacity. A missing write scope remains read-only. [MCP results](../../tests/compatibility/test_native_workflow_tool_receipts.py) require the matching approved execution, actual tool receipt and schema. A rejection terminates the pending node. Integrated retests covered 11 delegation and six MCP cases.
- **Standalone JavaScript.** A parent `package.json` outside the read grant broke bare scripts in a nested workspace on the bundled Node 26.15.0. [Six Windows tests](../../apps/server/src/runtime/workspace/inputs/bundled_node.rs) exercised eval, CommonJS, ES modules, both valid and invalid package manifests, module-relative reads and test workers. Two installed-Node cases and the [build fingerprint](../../tests/client/sidecar-fingerprint.test.mjs) also passed. See the [path caveat](../guides/studio-development.md#check-a-standalone-windows-installation).

### Integration review · 2026-12-26

- **Context accounting.** The Rust workspace run with legacy fixtures passed 1,577 cases, failed one and left 17 opt-in tests or child helpers. The failing legacy metrics fixture lacked a snapshot identifier and version. Reinstating both preserved the identity check. A separate test using real native capture exposed empty latest estimates. The inspector now reads per-attempt costs alongside older diagnostics, keeping partial and provider-reported counts separate. Both cases passed individually.
- **Single ticket.** The [original request](../../evals/scenarios/meeting-room.json) was replayed with a controlled planner proposing three linked stages. One local response produced a single ticket containing the full instruction. This exercise stopped before development. Four [service checks](../../tests/compatibility/test_native_single_order.py) cover initial admission, the original recipient, follow-ups and handoffs.
- **Independent verification.** Two [workspace cases](../../tests/compatibility/test_native_local_checks.py) initially reported `source_acceptance_owner_missing`. Distinct named recipients now retain their own checks when a planner omits an unqualified local test sentence or splits one deliverable into local stages. The exact passages remain attached. Six Rust cases cover explicit checks, Chinese offsets, extra instructions, unrelated recipients, cross-project edges and ambiguous stages. Neither receipt is enough on its own.

### Windows packaging and historical compatibility · 2026-12-26

| Check | Evidence |
| --- | --- |
| API inventory | The packaged server returned 196 paths, 243 operations, 546 models and 42 event kinds. No missing or unexpected operations. |
| Packaging | Five checks covered native imports, archive content and integrity, and Electron fuses. No signing certificate was configured. The service receipt begins `4766edfab186`. |
| Recovery | The paired programs and a synthetic cold copy passed preparation, verification, activation and rollback. Both the old database and the cold copy retained their hashes. Opening the old Studio path before and after an authorized update also succeeded. |
| Replacement | 13 Windows installer probes passed. A separate update test initially staged only two executables and failed to bind the incomplete image. Staging the full package passed without changing release checks. |
| Read-only review | A sealed current-26 copy passed `verify-profile --views` in 149.066 s. The first check with the earlier pre-archive digest was correctly refused. The post-archive receipt verified 6 visible workspaces, 34 sessions, 66 runs, 4,108 messages, 631 checkpoints, 396 paths, 98 changed files, 97 diffs and 2,350 evidence items. |
| Desktop | The [history reader](../../tests/client/history-review-live.test.mjs) exercised imported synthetic sessions and managed work in Electron. The ordinary and managed profiles had 13 and 18 successful GETs respectively with unchanged digests. A 560-pixel window showed the saved permissions, environment and localized read-only state. No provider was resolved. |

No user profile was activated. The [portable probe](../../tooling/development/portable-service.mjs) made 20 local completions across two starts and five sessions. It covered CLI, chat, denial, approval, dispatch, independent review, Markdown and recovery. It does not establish clean-machine or external provider results.

### Candidate regression checks · 2026-12-26

The first Windows release passed 1,046 of 1,049 HTTP compatibility tests. The rebuilt installer (`8b5be9990878`) and service manifest (`561e8a3b853a`) passed the five packaging checks. The [portable probe](../../tooling/development/portable-service.mjs) used only System32 on PATH and completed 20 local calls in five sessions over two starts. A fresh paired-program rehearsal returned the original synthetic database and backup byte for byte. None of these runs proves a clean Windows installation.

All 82 affected tests passed on the new release. The set contains the three original failures, 74 adjacent tests and five new regressions. Matching test IDs across runs leaves no unresolved failure. The full suite ran once.

| Discovery | Change and proof |
| --- | --- |
| [Five projects](../../tests/compatibility/test_native_batch_projects.py) took 54 model requests instead of 53 | The preflight missed ordered checks of a failed process and a fresh successful invocation in the same executed method. It now distinguishes them without merging branches or reusing one result. This only informs the preflight. The replay used 53 calls, verified all seven outcomes and tested invalidation. |
| [Unbound session](../../tests/compatibility/test_native_unbound_reads.py) advertised a file reader too early | Standard mode requires explicit discovery before the next request can offer the tool. Minimal mode keeps its restricted reader. Both preserve approval before external access. |
| [MCP startup](../../tests/compatibility/test_native_mcp_startup.py) retry failed with HTTP 412 | The test client used the approval version for the request. It now submits both versions independently. Mixing them still fails before startup. |
| [Usage activity](../../tests/compatibility/test_native_usage_activity.py) reported four unknown requests | The runtime labels the job at capture. Two implementation and two independent verification requests survived restart. Only public tool names and estimates enter the diagnostic. Tool results are part of message counts, and estimated input stays separate from provider usage. |

### Three alternating Windows load pairs · 2026-12-26

With packaged manifest `561e8a3b853a`, [Rust](../../tests/benchmarks/test_native_saturation.py) and the [legacy reference](../../tests/benchmarks/test_hyperagent_saturation.py) each passed 84/84. Every run reached 24 executions and 10 model slots, served 142 controlled local calls and independently closed both sets of 14 orders with one final notification each. The business and process timeouts stayed at 120 and 200 seconds.

| Order | Service | s | Writer P95 ms | Claim P95 ms | Peak MiB | Released MiB | Service + browser peak MiB | With driver peak MiB | With driver settled MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1-N | Rust | 5.29 | 115.39 | 60.30 | 116.17 | 102.88 | 1718.17 | 1923.19 | 625.13 |
| 2-L | Python | 39.33 | 756.77 | 888.36 | 395.95 | 342.50 | 1990.21 | 1990.21 | 680.33 |
| 3-L | Python | 39.84 | 770.97 | 906.24 | 399.89 | 342.65 | 2029.18 | 2029.18 | 682.69 |
| 4-N | Rust | 5.40 | 109.54 | 58.89 | 116.50 | 106.61 | 1701.22 | 1904.45 | 629.54 |
| 5-N | Rust | 5.13 | 110.52 | 49.66 | 116.10 | 109.49 | 1687.04 | 1890.95 | 632.17 |
| 6-L | Python | 41.35 | 892.06 | 956.33 | 400.00 | 337.77 | 2060.61 | 2060.61 | 684.94 |
| Median | Python | 39.84 | 770.97 | 906.24 | 399.89 | 342.50 | 2029.18 | 2029.18 | 682.69 |
| Median | Rust | 5.29 | 110.52 | 58.89 | 116.17 | 106.61 | 1701.22 | 1904.45 | 629.54 |

The median elapsed time fell 86.7% and claim P95 fell 93.5%. All five service medians met their [targets](../roadmap/core-service-rust-migration.md#performance). Python recorded 3,880, 3,884 and 3,887 lock acquisitions. Rust recorded 1,031 committed writer jobs in each run. Those queue populations differ. The same 28 claims per run are directly comparable.

Python shares a process with the driver and model fixture. Rust runs separately. The service-only release sample is after teardown for Python and while live for Rust. Counting the driver, service and browser on both sides reduced sampled peak working set by 6.1% and live working set by 7.8% at 296–321 ms after completion. There were 94–96 tree samples per native run and 798–811 per legacy run. The largest sampling gaps were 227.32 and 288.88 ms respectively. These sums can count shared pages more than once and miss short peaks. This workload does not measure real model latency.

### Windows inspection and the interaction limit · 2026-12-26

The archived profile passed a second foreground check with the `561e8a3b853a` package. In ZeekTest, opening `sundial-1219e` showed the saved permissions, execution environment and all seven checkpoints. The latest retained **18 passed and two blocked**. Both explanations opened. The file link opened `cli.py` in the correct checkpoint, and switching to split view preserved the selection. The HyperAgent assignment opened the same workspace conversation and the return link restored the original objective. The saved model displayed as `gpt-6.1-terra`. Studio exited normally and its dedicated reader stopped.

Access to the 8.1 GB inactive profile took 77.7 seconds before the reader announced readiness. This path verifies the complete projection, files, canonical entity stream, graph, SQLite integrity and foreign keys. It runs before opening the review listener, outside ordinary conversation reads. The [stream encoder](../../adapters/storage/native/src/history/stream.rs) now borrows strings and reuses its buffer across 8,892,661 fragments. With the same archive receipt, one `verify-profile` pair went from 82.427 to 72.162 seconds, with peak working sets of 80,429,056 and 80,662,528 bytes. This single pair cannot separate cache effects. Twelve checks covered corrupt data, missing ownership, reimport and read-only views.

Two production renderers in [the mixed workload](../../tests/benchmarks/native_studio_workload.py) completed 20 read-only orders after five simultaneous calls were released. There were 24 trusted clicks while a 481-message conversation and 80,000-line diff were open. At the reported 32 Hz the median idle frame was 31.3 ms. The original two-frame measurement gave 61.5 ms P95 for expansion, **above 60 ms**, and 61.6 ms for details against 100 ms. Click handling took 6 ms P95, the measured task HTTP calls 1.62 ms P95. There were no long frames. Event Timing measured 96 ms P95 to the next paint. No display setting or timeout was changed.

<a id="windows-gate"></a>

### Final Windows validation for the CLI and history changes · 2026-12-26

For commit `69ea221`, the SHA-256 prefixes are `bf0457bbb922` for the installer, `49ae1cde4691` for the manifest and `e94e41bd5100` for the server. The [inventory](../../evals/scenarios/core-service-v1.json) matched all 243 operations. The package tests, standalone probe, paired upgrade and rollback passed again. The original synthetic profile and cold backup retained their digests.

| What was checked | Result |
| --- | --- |
| Foreground desktop | Using a new isolated profile, the service checked the sealed copy in 79.1 seconds during other tests. The `sundial-1220c` assignment opened the correct conversation, seven checkpoints and the `sundial.py` diff. The saved **11 passed and 8 blocked** remained intact. Returning to the goal and exiting worked. |
| Windows development | Seven host and browser checks passed. Two launcher checks first spent their 45-second window rebuilding Rust. After preparing the runtime, the ordinary and debug launches both passed in a combined 6.62 seconds with the same deadline. The release rebuild itself took 97 seconds. |
| [Package CLI](../../core/verification/native/tests/cli_entry.rs) | Bind an unambiguous entry, including a package main and an unchanged named script. A second candidate, a renamed interpreter or a different launch cannot prove the entry. Repeating a method via package import and test discovery counts once. |
| [Keyed retries](../../tests/compatibility/test_native_retry_bindings.py) | A scripted local model and a real Windows execution broker ran seven named methods for a stateful counter. There were seven method-bound launch records. One independent review passed without a repair. Tests change the stored total and check decisions and side effects separately after success and refusal. The old meeting-room coverage and measurement replays still passed their original assertions. |
| Affected checks | 72/72 across 12 suites, including the counter, sealed browser projects, five workspaces, review closure, workflow acceptance and benchmark reuse. The source policy, command witness and API checks used isolated fixtures. No inference was billed. |

Repeating the mixed workload closed 20/20 orders. At 32 Hz the median idle frame was 31.2 ms, task HTTP P95 was 1.85 ms, content appeared in the DOM at 35.7 ms P95 and details reached the second frame at 61.8 ms P95. The expansion P95 of **61.7 ms remains over the 60 ms target**. The pointer is dispatched immediately after the preceding frame. Both observations require two animation frames. The fixed ceiling needs another run on a suitable display. The 24 event timing samples gave 88 ms P95 to the next paint and zero long frames.

<a id="paired-gate"></a>

### Final paired run on the same host

The `67dd6b8d719c` package and baseline each reached 84/84 in the same six-slot sequence with no timeout or change to concurrency. Every run consumed 142 local calls and completed two independent objectives. The earlier comparison above uses the same measurement boundaries.

The [old](../../tests/benchmarks/test_hyperagent_saturation.py) and [native](../../tests/benchmarks/native_service.py) runners now wait for the same owned browser process through shutdown. Both retain the 12-second deadline and reject a nonzero status or timeout, even when a cleanup marker exists. The Windows waiter finishes before its handle is released. The old workload starts its dedicated interpreter with `-X faulthandler`. No evidence connects the previous access violation to browser shutdown.

The same host ran the original 24 execution slots, ten model slots and 120/200-second deadlines. The queue records contention at different boundaries. The service peak is a process counter. The tree peak is a maximum of simultaneous samples and may count shared pages more than once. Gaps below end at successful samples and do not bound a trailing period of missing observations.

| Order | Service | s | Writer P95 ms | Claim P95 ms | Peak MiB | Released MiB | Service + browser peak MiB | With driver peak MiB | With driver settled MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1-N | Rust | 4.76 | 103.00 | 44.43 | 114.76 | 106.00 | 1679.60 | 1883.92 | 626.59 |
| 2-L | Python | 34.23 | 619.91 | 851.22 | 398.10 | 340.10 | 2016.65 | 2016.65 | 676.50 |
| 3-L | Python | 34.03 | 649.10 | 862.89 | 398.22 | 341.93 | 2019.58 | 2019.58 | 690.60 |
| 4-N | Rust | 4.78 | 104.35 | 49.57 | 115.25 | 105.57 | 1688.86 | 1891.91 | 625.48 |
| 5-N | Rust | 4.61 | 99.38 | 49.93 | 115.76 | 106.93 | 1671.90 | 1876.68 | 626.78 |
| 6-L | Python | 35.35 | 663.56 | 841.22 | 401.48 | 337.74 | 2021.90 | 2021.90 | 677.90 |
| Median | Python | 34.23 | 649.10 | 851.22 | 398.22 | 340.10 | 2019.58 | 2019.58 | 677.90 |
| Median | Rust | 4.76 | 103.00 | 49.57 | 115.25 | 106.00 | 1679.60 | 1883.92 | 626.59 |

Medians of elapsed time and claim P95 decreased 86.1% and 94.2%. Queue P95 compares two different populations. Legacy lock acquisitions numbered 3863, 3863, 3867. Native writer jobs numbered 1031 per run. Including the driver, sampled working set fell 6.7% at peak and fell 7.6% at 289–313 ms after the work finished. Native and legacy tree sample counts were 83–89 and 689–716 with maximum gaps of 237.29 and 267.59 ms. Peaks varied across runs. No inference on model service cost or latency follows from local timing.

### Previous package 105f55f14582 and the interrupted comparison

The `105f55f14582` package and baseline each reached 84/84 in the same six-slot sequence with no timeout or change to concurrency. Every run consumed 142 local calls and completed two independent objectives. The earlier comparison above uses the same measurement boundaries.

| Order | Service | s | Writer P95 ms | Claim P95 ms | Peak MiB | Released MiB | Service + browser peak MiB | With driver peak MiB | With driver settled MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1-N | Rust | 5.12 | 122.54 | 50.61 | 116.44 | 103.77 | 1708.40 | 1913.14 | 623.89 |
| 2-L | Python | 39.41 | 792.79 | 1035.43 | 390.52 | 338.51 | 2015.37 | 2015.37 | 675.90 |
| 3-L | Python | 38.74 | 778.50 | 1240.96 | 416.24 | 342.64 | 1990.62 | 1990.62 | 681.65 |
| 4-N | Rust | 5.11 | 119.17 | 45.37 | 113.34 | 104.99 | 1696.77 | 1901.26 | 624.68 |
| 5-N | Rust | 5.12 | 111.39 | 44.15 | 115.82 | 107.62 | 1680.72 | 1885.63 | 630.82 |
| 6-L | Python | 35.68 | 764.91 | 719.66 | 402.22 | 345.16 | 1995.52 | 1995.52 | 683.70 |
| Median | Python | 38.74 | 778.50 | 1035.43 | 402.22 | 342.64 | 1995.52 | 1995.52 | 681.65 |
| Median | Rust | 5.12 | 119.17 | 45.37 | 115.82 | 104.99 | 1696.77 | 1901.26 | 624.68 |

Medians of elapsed time and claim P95 decreased 86.8% and 95.6%. Queue P95 compares two different populations. Legacy lock acquisitions numbered 3886, 3880, 3869. Native writer jobs numbered 1031 per run. Including the driver, sampled working set fell 4.7% at peak and fell 8.4% at 287–319 ms after the work finished. Native and legacy tree sample counts were 89–92 and 722–798 with maximum gaps of 273.78 and 289.65 ms. Peaks varied across runs. No inference on model service cost or latency follows from local timing.

The first series was incomplete. In slot 6 the legacy Python process terminated about nine seconds after launch, before reporting validated timings or outcomes. Its exit code indicated a Windows access violation. No matching application event or fault stack established the cause. R1 and R2 replayed that pair with Python fault tracing enabled. We then ran the complete series shown above in the original order. Neither the incomplete series nor the diagnostic pair contributed to the medians above.

<details>
<summary>First series and diagnostic replay</summary>

| Order | Service | s | Writer P95 ms | Claim P95 ms | Peak MiB | Released MiB | Service + browser peak MiB | With driver peak MiB | With driver settled MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1-N | Rust | 5.23 | 118.48 | 57.53 | 115.23 | 105.94 | 1693.45 | 1897.99 | 628.32 |
| 2-L | Python | 38.01 | 721.89 | 1161.26 | 392.65 | 346.02 | 1344.65 | 1344.65 | 688.79 |
| 3-L | Python | 38.60 | 751.26 | 938.83 | 389.30 | 341.39 | 1994.88 | 1994.88 | 680.72 |
| 4-N | Rust | 5.07 | 115.31 | 51.15 | 117.24 | 107.04 | 1710.18 | 1914.88 | 629.57 |
| 5-N | Rust | 5.06 | 110.89 | 56.03 | 113.68 | 107.36 | 1683.46 | 1887.95 | 630.85 |
| 6-L | Python | 0xC0000005 | — | — | — | — | — | — | — |
| R1-N | Rust | 5.10 | 116.37 | 49.02 | 115.92 | 108.25 | 1700.52 | 1905.20 | 628.34 |
| R2-L | Python | 36.68 | 685.18 | 1006.63 | 391.68 | 342.30 | 1325.37 | 1325.37 | 680.53 |

</details>

The isolated legacy process completed another six diagnostic runs with the original limits and fault handler enabled. All 168 work orders passed. Including the diagnostic pair, the preceding three complete pairs and the final three pairs, 13 legacy runs after the crash completed. There is no stack establishing why the first process exited. These six runs did not enter the paired comparison.

<details>
<summary>Six additional diagnostic runs · legacy only</summary>

| Order | Service | s | Writer P95 ms | Claim P95 ms | Peak MiB | Released MiB | Service + browser peak MiB | With driver peak MiB | With driver settled MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1-L | Python | 38.53 | 728.56 | 859.59 | 400.45 | 340.53 | 2023.48 | 2023.48 | 678.06 |
| 2-L | Python | 37.71 | 779.59 | 1081.20 | 391.12 | 341.16 | 2006.97 | 2006.97 | 676.36 |
| 3-L | Python | 39.39 | 816.57 | 946.28 | 411.00 | 339.72 | 2025.32 | 2025.32 | 677.01 |
| 4-L | Python | 38.09 | 693.11 | 999.93 | 402.03 | 344.84 | 1329.89 | 1329.89 | 682.98 |
| 5-L | Python | 37.36 | 716.77 | 1015.01 | 400.15 | 345.83 | 1342.49 | 1342.49 | 688.01 |
| 6-L | Python | 38.61 | 800.29 | 864.11 | 399.40 | 340.00 | 2000.88 | 2000.88 | 676.87 |

</details>

<details>
<summary>Earlier package 49ae1cde4691</summary>

The `49ae1cde4691` package and baseline each reached 84/84 in the same six-slot sequence with no timeout or change to concurrency. Every run consumed 142 local calls and completed two independent objectives. The earlier comparison above uses the same measurement boundaries.

| Order | Service | s | Writer P95 ms | Claim P95 ms | Peak MiB | Released MiB | Service + browser peak MiB | With driver peak MiB | With driver settled MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1-N | Rust | 5.24 | 121.10 | 44.05 | 115.55 | 104.43 | 1704.78 | 1909.66 | 624.16 |
| 2-L | Python | 39.20 | 814.16 | 1062.53 | 418.49 | 348.09 | 2010.73 | 2010.73 | 689.88 |
| 3-L | Python | 39.39 | 766.00 | 1040.29 | 401.51 | 343.91 | 1334.85 | 1334.85 | 681.90 |
| 4-N | Rust | 5.03 | 125.26 | 55.89 | 114.36 | 108.86 | 1680.65 | 1885.62 | 628.73 |
| 5-N | Rust | 4.91 | 111.48 | 47.27 | 115.85 | 112.55 | 1678.64 | 1882.40 | 633.07 |
| 6-L | Python | 38.30 | 739.99 | 870.30 | 390.42 | 342.22 | 2041.63 | 2041.63 | 680.36 |
| Median | Python | 39.20 | 766.00 | 1040.29 | 401.51 | 343.91 | 2010.73 | 2010.73 | 681.90 |
| Median | Rust | 5.03 | 121.10 | 47.27 | 115.55 | 108.86 | 1680.65 | 1885.62 | 628.73 |

Medians of elapsed time and claim P95 decreased 87.2% and 95.5%. Queue P95 compares two different populations. Legacy lock acquisitions numbered 3877, 3882, 3877. Native writer jobs numbered 1031 per run. Including the driver, sampled working set fell 6.2% at peak and fell 7.8% at 295–315 ms after the work finished. Native and legacy tree sample counts were 89–95 and 774–799 with maximum gaps of 255.15 and 288.5 ms. Peaks varied across runs. No inference on model service cost or latency follows from local timing.

</details>

<a id="restart-gate"></a>

### Forty rounds with one process restart

The [Windows replay](../../tests/benchmarks/test_native_endurance.py) passed 400/400. The 40 rounds took 109.58 s of business time. Both tests, including the screenshot receipt check, took 124.76 s. Of 1,653 local calls, 13 simulated rate limiting. Replaying the last request after the restart at round 20 returned the same objective with zero new calls. Neither idle period generated a request. Database integrity, foreign keys and browser cleanup passed after each stop.

| Round | Working set MiB | Private commit MiB | Default heap allocated MiB | Committed heap MiB | SQLite MiB | Handles | Threads |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 96.98 | 71.84 | 49.74 | 66.91 | 9.96 | 220 | 43 |
| 20, idle | 119.27 | 94.33 | 56.00 | 88.61 | 12.83 | 230 | 43 |
| 21, new process | 101.91 | 77.21 | 53.13 | 72.18 | 13.48 | 221 | 44 |
| 35 | 112.89 | 88.97 | 57.69 | 90.24 | 14.79 | 226 | 43 |
| 40, idle | 112.01 | 87.85 | 55.28 | 93.92 | 11.84 | 226 | 43 |

From each process’s first sample to idle, default-heap allocations changed by 6.26 and 2.15 MiB. Committed heap changed by 21.70 and 21.74 MiB. The samples included 220–230 handles and 41–46 threads. Columns overlap. Interpreting retained capacity separately from live allocations is important. This run cannot rule out a long-term leak. The separate 24-hour replay remains deferred.

<details>
<summary>Previous restart measurements · 49ae1cde4691</summary>

The [Windows test](../../tests/benchmarks/test_native_endurance.py) completed 400/400 orders. Its 40 timed rounds totaled 111.88 s. The two tests, including a separate screenshot receipt check, took 127.67 s. The 1,653 local requests included 13 simulated rate limits. Replaying the last request after restarting the service at round 20 returned the same objective and issued zero new requests. Both idle periods stayed quiet. Both clean exits passed integrity and foreign key checks, with no browser processes left over.

| Round | Working set MiB | Private commit MiB | Default heap in use MiB | Heap committed MiB | SQLite MiB | Handles | Threads |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 97.44 | 72.66 | 49.24 | 67.48 | 10.01 | 222 | 44 |
| 20, idle | 127.48 | 102.89 | 55.72 | 97.53 | 13.51 | 222 | 41 |
| 21, new process | 100.94 | 76.40 | 50.67 | 71.45 | 11.81 | 220 | 43 |
| 35 | 112.80 | 90.74 | 58.22 | 88.95 | 16.44 | 223 | 41 |
| 40, idle | 115.99 | 92.80 | 56.39 | 91.50 | 14.15 | 219 | 41 |

The counters overlap. The first process held 6.48 MiB more heap allocations and committed 30.05 MiB more heap space at the end than at the first observation. The second held 5.72 MiB more and committed 20.05 MiB more. SQLite and allocated memory both fell after round 35. There was no sustained rise in handles or threads. The data support tracking retained capacity separately from allocations. They cannot establish the absence of a leak. The [historical Python run](stability.md) retained the same process across the service restart and included unrelated load. Its 638.25 seconds are context only. The separate 24-hour replay remains deferred.

</details>

<a id="model-route"></a>

### Model discovery on the Windows package · 2026-12-26

| Observation | Evidence |
| --- | --- |
| Before the fix | Studio saved the OpenAI connection. Discovery returned no catalog after 21.08 seconds. The native client had disabled implicit proxies and the provider gate rejected every explicit route. A direct, unauthenticated check timed out after 20.02 seconds. The same endpoint through the configured route returned HTTP 401 in 1.24 seconds with no credentials. |
| After the fix | With the same isolated profile, Studio loaded 95 candidates in 2.33 seconds, including the exact `gpt-6.1-terra` model. Only discovery ran at this point. The previous unknown result is retained separately. |
| Route policy | [Provider routes](../../adapters/network/native/src/provider.rs) use the host environment or [manual Windows settings](../../adapters/network/system/src/lib.rs). The route is bound to the endpoint, rechecked before key resolution and admission, and pinned across pages. No redirect, automatic retry, certificate override or workspace-supplied proxy. Loopback stays direct. A proven pre-connect discovery failure is distinct from an unconfirmed inference. |

The `b02af7d` package has installer, manifest and server SHA-256 prefixes `b8e61ba37d29`, `43588fe4d27c` and `73edf17a1c73`. All 243 operations matched. Five packaging checks, 44 packaged API cases and a portable launch with 20 local completions passed. The [model transport tests](../../adapters/models/native/tests/transport/routing.rs) include a route change between pages. The earlier candidate also passed three opt-in browser lifecycle tests including loss of the desktop owner and eight [bundled Node tests](../../apps/server/src/runtime/workspace/inputs/bundled_node.rs) covering nested modules, hard links and file boundaries.

<a id="live-handoff"></a>

### Real workspace handoff and offline replay · 2026-12-26

The [meeting-room comparison](results.md) covers two separately authorized runs. Studio sent one original request per isolated conversation using OpenAI `gpt-6.1-terra`. The first delivery contained five files. The second used runtime manifest `67dd6b8d719c`, delivered four files and repaired a capacity overflow. The UI showed progress, evidence gaps and the blocked result without extra inference. Neither run received a follow-up or a manual retry.

| Finding | Corrective check |
| --- | --- |
| A tool advertised a longer timeout than the execution policy allowed. A test tried to write to the read-only tree. | The tool projection now advertises the actual policy and the read-only file boundary. Neither the deadline nor the workspace grant changed. |
| A directory was recorded as a dependency, but authorization covered the individual files. An inline command was cited as a named test. | Only an expressly captured, still readable directory can expand to its closed files. New receipts expose valid references. A diagnostic can block its observation without discarding other valid items. Conflicting declarations and missing permission still fail. |
| The first plan had no unique Python program. A repair or narrower test selection could lose its entry. | Windows checks covered a checkpoint round trip, attempts to substitute the executable, a newly introduced package entry, and relative launches without identity. Real source hashes recovered `cli.py` and identified the missing same-key CLI tests before independent review. |
| Reviewers repeated a fixed-input script. The first fix still misread a request for reproducible tests as an instruction to repeat a measurement. | The old package reproduced the error with a local provider. Using the original receipts in memory, both collection requests can now cite the developer's result if the first repeated run is avoided. Goal and forced samples still require execution. A newer conflicting receipt still blocks older ones. |

The replay retained eight original passages and all 14 observations per proposal. Rechecking the canonical reports reproduced their versions. The missing launches and unsupported assertions kept both results blocked. The checks used immutable inputs, no additional model calls, and no edits to the original task or its status.

<a id="sender-gate"></a>

### Verified Windows build

Studio at `0f2d6d1` produced installer `9cfdd07f11b9`, runtime manifest `105f55f14582` and server `b0c65e633612` (SHA-256 prefixes). All five package checks passed. All 196 paths, 243 operations, 546 contract models and 42 event types matched the reviewed inventory. With only System32 on the search path the standalone check started twice, made 20 local requests and exercised approvals, refusal, dispatch, independent review, Markdown export and recovery. The package is unsigned.

- **Existing messages.** Studio showed the same work order twice as a failure count and an English warning. A single matching blocked or failed notice now explains the result in the selected language. A source link is retained. Unrelated, conflicting or multi-workspace records stay separate.
- **Traceable ownership.** The user content kept its original role and digest, but lacked the old forwarding tag. The message page and detail query now check the saved dispatch against owner, version, digest and input. The sender returned to the exact HyperAgent request. Both progress and outcome links opened the original workspace. The isolated client exposed 38 checkpoints and five files. Selecting `test_reservations.py` from step 37 opened its diff, switched to split and back, and returned to step 37.
- **Regression checks.** Before the sender correction, 205 packaged compatibility cases passed. The corrected package passed 110 targeted cases. Test sets overlap. Sender and notice changes passed two client groups of 77 and 73 tests, both TypeScript checks, ten storage cases and the offline dispatch checks. Opening the saved delivery kept the source hashes, single coordinator request, 31 workspace calls and three review records intact. SQLite integrity and foreign keys passed.

<a id="current-candidate"></a>

### Current Windows candidate · 27 December

The [fourth task](results.md) ran on `a47a844` with service `f5a0c6240e26` and runtime manifest `b797263b46b9`. The packaged service passed 47 compatibility cases, including approval, isolation, context and recovery. A two-start sidecar check used 20 local completions. The agent made a proactive edit. The final nine tests passed. A separate check exposed a nested input exception.

The follow-up `788ace5` used service `b5cf9507ca0c` and manifest `4757742a2de8`. Its unsigned installer starts with SHA-256 `c7d549e11f71`. All 243 operations matched. Five packaging checks and eight focused compatibility tests passed. [Offline replay](results.md) matched the predicted line with the real exception. Studio reopened the saved reply, four paths and 27 checkpoints. Selecting a path opened that file. No second paid request was sent.

### Previous autonomous Windows candidate · 27 December

The [third live task](results.md) used server `74d01ba90bb5` and manifest `f1378e3557ab`. The initial client showed the reply automatically. Its unread dot stayed visible because the native notification ID and rendered anchor differed. The corrected client marked just the visible conversation read. Reopening the same profile confirmed all three conversations, four changed files, the diff, 23 checkpoints and both directions of the assignment link. No replay or extra model request ran. The final unsigned installer starts with SHA-256 `3c1ad072deab`. Only the client changed after the live task.

**Coverage across builds.** The [contract](../../contracts/runtime/harness.schema.json), runtime and Studio changes are in `0248935`, `7879737` and `0617b1b`. The latest results for the 387 current test IDs in 46 native compatibility files all passed. This includes both former skips from the five-project fixture. Of these tests, 12 and nine ran directly against the packaged service in the two groups below. The Rust cursor and storage suites, release-only Node sandbox checks, UI regressions, type checks, Clippy and the bilingual catalogs were checked separately. Counts from overlapping reruns are not added together.

- **Runtime.** One workspace invocation per generation. The [completion tests](../../tests/compatibility/test_native_autonomous.py) cover a failed check followed by repair, read-only delegation, archival, tool discovery and fresh process boundaries. [Measurement tests](../../tests/compatibility/test_native_process.py) reused a developer's benchmark with a 270-passage input and no review checklist. A captured command was not repeated on checkpoint replay.
- **Isolation.** All 243 operations match. The [contract check](../../tooling/rust_inventory.py) admits the new version only if removing that one enum value restores both original hashes. The frozen migration baseline is unchanged. The package passed five binary checks, 20 local model completions across two service starts, 12 packaged scenarios and nine protected handoff and release cases. Two simulated approval checks failed their first file assertion under load, then passed focused rechecks and six rounds with changed inputs and replaced grants as controls. The first failure was not reproduced.
- **Decision.** The autonomous receipt is execution history only. Neither a passing formal report nor new authority can be derived from it. The live run exercised test expansion after success. A model fixing a failed product test remains unobserved in this sample.

### Previous Windows candidate · 26 December

The package with code from `37282af` and `4f3b2d9` was checked offline. SHA-256 prefixes are `cb8f1aa51cba` for the unsigned installer, `4f3f7ef6d521` for the manifest and `b3f0f296d22e` for the server. All five package checks passed. All 243 operations matched. Two isolated starts covered 20 local calls in five sessions, including approval, denial, dispatch, independent review, Markdown and recovery.

- **Evidence.** The verification crate passed 288 default tests plus two explicitly selected archived cases. The five saved 1226b review stages were reconstructed in memory with the original plan digests. The three submissions reproduced 1, 9 and 9 passes out of 14, including the defect at the second submission. Reapplying each original passage mapping preserved the assessment version and Markdown. Database integrity and foreign keys were clean.
- **Windows behavior.** The [process](../../tests/compatibility/test_native_process.py) and [retry](../../tests/compatibility/test_native_retry_bindings.py) cases were part of 69 passing packaged tests. A second collector could cite the previous sample without a new process. Both a complete submission and one using only assigned IDs for the requirement text passed with matching evidence. Required independent measurements still started new processes. The service did not change the live verdict.

### Package used for the second live task

This package included production change `5d5e0ba`. The 5/5 package checks ran with `19d1718`. The installer, runtime manifest and server SHA-256 prefixes are `11491fad8602`, `67dd6b8d719c` and `3675ccd3fc82`. The application archive retained `2459e746ab66`. No certificate was configured. The contract check had no missing, additional or changed operations. Two standalone starts completed 20 local calls across five sessions, covering the CLI, approval, refusal, dispatch, review, Markdown and recovery.

**Existing programs.** A library assertion had been able to support a restart claim if the task only created tests. A change to one helper could also override an explicit module. The [entry tests](../../core/verification/native/tests/cli_entry.rs) and [observation tests](../../core/verification/native/tests/observed_cli_entry.rs) now cover 66 cases. Only an authenticated launch may identify an unchanged program. A recorded deletion can retire obsolete inputs after a later developer launch. It cannot establish a new result. The [Windows API cases](../../tests/compatibility/test_native_retry_bindings.py) passed 5/5, including the tests-only delivery with both existing source files unchanged. The original 1220c replay kept 17/17, 16/17 and 17/19. Both 1226a proposals still blocked at 6/14 and 5/14. Recalculating and rendering each proposal preserved its version.

**Concurrent delegation.** Five tests using the [five-project workload](../../tests/compatibility/test_native_batch_projects.py) and [seven-project review](../../tests/compatibility/test_native_release_council.py) passed using a scripted local endpoint, archived inputs and new execution receipts. The [overlap check](../../tests/compatibility/native_parallelism.py) matches each work item to the original assignment, session, development, run, generation and successful main invocation. It uses half-open lifetimes, excluding time in the queue. The measure describes simultaneous active invocations. It includes waiting inside the invocation and does not measure simultaneous model requests or CPU cores.

| Scenario | Work items | Outcomes | Peak / slots | First interval at peak |
| --- | ---: | ---: | ---: | ---: |
| Development | 5 | 7/7 | 5/5 | 1.021 s |
| Local audits | 7 | 7/7 | 5/5 | 0.869 s |
| Audits and coordinator summary | 7 | 8/8 | 5/5 | 0.966 s |

Archiving one source invalidated its dependent outcomes. The coordinator produced the eighth result without generating an eighth order. No paid inference ran during these checks.

**Two windows.** One window held 481 messages and an 80,000-line diff. The other completed 20/20 tasks and 24 trusted clicks. On this 32 Hz display the idle frame interval had a 31.3 ms median. The [original check](../../tests/client/helpers/hyperagent-mixed-views.cjs) waits through a second animation frame. At P95, click handling took 4.1 ms, service time 1.69 ms and content appeared in the DOM after 33.7 ms. Expansion took **62.2 ms against 60** and details took 62.3 ms against 100. Chromium reported a click-to-paint P95 of 96 ms and no long frames. These are separate metrics. The same test measured 61.6 ms expansion with manifest `105f55f14582`. Display settings and thresholds stayed fixed. Expansion still blocks release.

**Final build checks.** In Studio the original workspace message opened its exact assignment through the sender link. The HyperAgent conversation showed one accepted assignment, a five-file update and one blocked result. The outcome link returned to the same workspace. The session still listed 38 checkpoints. Step 37 opened the `cli.py` diff among five changed files. After normal shutdown, the five source digests, coordinator turn, 31 model operations and three verification records were unchanged. SQLite integrity and foreign keys passed.

| Check | Evidence |
| --- | --- |
| Release and history | 16/16 cases for repeat migration, rollback, pause, fresh approval, revocation and recovery of an interrupted commit. |
| Targeted regression | 87/87 across task ownership, workflow acceptance, workspace boundaries, verification, notification and archived browser cases. The two archived cases used separately compiled Rust tests and real Electron on frozen P4 and LumenBoard inputs. |
| Architecture and contracts | 26 entry and dependency checks passed. Verified 243 operations, 546 contract models, 95 request validators, 83 provider definitions and eight runtime schemas. |
| Workload integrity | 21 fixture checks passed, including failure after a cleanup marker, cancellation and a single drained waiter at the original timeout. |
| Sealed `current-26` history | The distributed `zeekagent-migrate verify-profile --views` checked the inactive 8.1 GB copy in 96.468 s. The pre/post file digests matched. All visible counts matched the earlier receipt, including six workspaces, 34 sessions, 66 runs, 4,108 messages, 631 checkpoints, 98 changed files, 97 diffs and 2,350 evidence records. No profile was activated. |
| Windows lifecycle | 19/19 across the service manager, concurrent launch, closing and reopening. The close test required a hidden window within 500 ms, one shutdown request, service exit code zero and completion of the final storage step. |

---
status: current
reviewed: 2026-12-29
---

# Choose a verification path

[简体中文](README.zh-CN.md) · [Handbook](../README.md)

Start with the smallest check that demonstrates the behavior. For a defect, reproduce the failing case before editing the implementation. Keep the daily Studio profile and real projects outside automated tests.

| Surface | Run from the repository root |
| --- | --- |
| Startup and architecture | `npm run test:entry` and `npm run check:architecture` |
| Renderer | `npm test -- tests/client/hyperagent-message-panel.test.tsx` |
| Core policy | `npm run core:test -- -p zeekagent-coordination` |
| Public contract | `npm run check:contracts` and `npm run test:contracts` |
| Documentation | `npm run test:docs` and `npm run check:docs` |
| Windows runtime | `npm run prepare:sidecar` then `npm run test:sidecar` |
| Packaged desktop | `npm run desktop:pack` checks the built image and native executables |

## Validate the real desktop

Use a disposable profile and a dedicated project. Inspect a previous task and its changes, switch languages and themes, and try keyboard navigation at a narrow width. Decline an approval, disconnect and reconnect, and verify pending work before closing. Test restoration only on a disposable project. Select a checkpoint, review the impact preview, restore it and confirm the files, source messages and permissions agree with that boundary.

Run `npm run test:desktop-live` after preparing the runtime for the Windows integration suite. The checks include hiding the window within 500 ms of closing, rejecting a second launch during shutdown and confirming that the service stops and flushes its store.

## Test the real service without a model account

The [coordination checks](../../tests/compatibility/coordination/) launch the packaged service with an empty profile and a private loopback model. Every request goes through the real HTTP client boundary. Test sessions exercise routing, verified deliveries, report visibility, read grants, interruption and replay. Use a Windows x64 host with Node.js, the Rust MSVC toolchain and the installed desktop dependencies. Run `npm run core:setup` once to cache the locked native dependencies. The measurement commands build their helper offline.

~~~powershell
npm run prepare:sidecar
npm run test:compatibility
npm run eval:load -- --screenshots
~~~

The screenshot check requires one successful simulated order and five local model requests. It checks the image digest against the archived browser report and rejects mismatched session, run, generation and report identifiers.

### Verify checkpoint recovery

After preparing the runtime, run `node --test --test-concurrency=1 tests/compatibility/runtime/checkpoints.test.mjs tests/compatibility/runtime/terminal-continuation.test.mjs`. The private service uses a loopback model. Each test starts with disposable files and its own database.

| Action | Required result |
| --- | --- |
| Pause, restart and continue | Keep the existing run, generation, messages and completed operations. Do not repeat a successful tool. |
| Cancel at a confirmed pause or receive a definitive provider rejection | Allow explicit continuation only from the latest matching agent checkpoint. Apply eligible pending guidance once. An unknown request outcome must still block resubmission. |
| Continue after earlier tasks edited the same project | Compare the original working copy and the continuous sequence of recorded file hashes. Keep each turn’s changes separate. Refuse missing links, intervening edits and superseded permissions. |
| Change files, grant, task owner or verification status | Refuse stale recovery, including after refreshing a diff baseline or editing a file while waiting for a worker. Never reopen a stopped objective or renew exhausted review attempts. |
| Preview and confirm historical replay | Keep the source and create one new run with the original boundary. Reject stale consent, an expired preview, another session or access outside the approved files. |

The [interactive browser driver](../../tests/client/helpers/run-mixed-load.mjs) can also exercise cancellation during desktop use. Prepare the sidecar, run `npm run build`, set `STUDIO_MIXED_RECOVERY=1` and start `node tests/client/helpers/run-mixed-load.mjs`. In the temporary directory printed by the driver, write `{"action":"start"}` to `command.json`. After the second browser cycle the first task reads a missing file three times to trigger a confirmed pause. The driver cancels and continues that task. Wait for all five tasks to finish in `run-state.json`, then write `{"action":"finish"}`. Check the completed operation identities, process count and source hashes. An accepted continuation may wait for a worker before its run version advances. These controls do not change the 24-slot workload.

### Reproduce cross-workspace checks

These Windows checks use a local model simulator, an isolated data directory and the real runtime. Keep the original permission checks enabled. Start with `npm run prepare:sidecar`. Run the following commands separately so that workspaces and recordings never cross scenarios.

| Command | What to check |
| --- | --- |
| `node tests/compatibility/archives/projects.mjs --reference` | Five projects run concurrently. All seven requirements need current evidence. Archiving a source invalidates dependent findings. |
| `node tests/compatibility/archives/projects.mjs --reference --mode missing-keyboard` | Replacing narrow-screen keystrokes with clicks must prevent completion even when the visible state matches. |
| `node tests/compatibility/archives/council.mjs --reference` | Seven read-only reviews and one joint release decision. An unsupported citation must block the decision. |
| `node tests/compatibility/browser/handoff.mjs --reference` | Inspect the transferred module, the recipient and revocation. A local page check cannot prove contact with a separate service. |
| `node tests/compatibility/browser/replay.mjs --reference` | Check desktop and narrow views, touch input, saved data and fault controls in the browser. |
| `node --test tests/compatibility/runtime/missing-browser-proof.test.mjs` | Passing a logic suite alone cannot satisfy explicit browser interaction requirements. |

`--reference` selects controlled examples. To check a specific archived delivery, use the corresponding driver's `--help` and supply an authorized archive. A missing file or a mismatched digest invalidates the comparison. Keep real provider results [separate](results.md).

## Compare workloads

Run `node evals/runners/runtime.mjs` to check the installed runtime against the checkout. The [load driver](../../tests/benchmarks/workload.mjs) uses a private database and a real Electron browser. The local model never contacts a provider. Keep code, package and host conditions fixed. A change to the runtime manifest invalidates a sample.

| Command | Required observations |
| --- | --- |
| `npm run eval:load` | Two objectives with 14 work orders each. Reach 24 active runs and 10 simultaneous model requests before releasing the first wave. Verify 28 independent result owners, two browser receipts, 142 model requests and one final notification per objective. |
| `npm run eval:load -- --smoke` | Run two ten-order rounds with one service restart, a contended writer, one rate-limit reply and no extra call during replay. |
| `npm run eval:load -- --endurance` | Exercise the full 400-order restart scenario below. |
| `npm run eval:load -- --day` | Opt into a full day of paced rounds and assess the final six hours. |
| `npm run eval:load -- --studio` | Exercise two installed Studio bundles in separate windows. Run `npm run desktop:pack` first. |

The 24-slot trial keeps the 120-second workload deadline, 200-second driver deadline and eight-second HTTP timeout. For a comparison, alternate builds in at least three pairs, keep all failed attempts and use the median of the per-run P95 values. Record tool failures, timeouts and integrity failures separately.

- **Latency.** `claims` measures the time between the persisted creation and the first running event. `writer_queue` measures admission to the shared writer. `event_loop` belongs to the Node driver. `desktop` describes the browser host.
- **Memory.** Compare `service_mib` with `service_and_browser_peak_mib`. The native observer samples the service and browser job together about every 50 ms. `with_driver` adds the driver once. Summed working sets can include shared pages. Check sample counts, `max_gap_ms` and the actual delay of the idle sample. A single peak cannot establish a leak.
- **Shutdown.** Require the browser cleanup receipt, a successful exit within 12 seconds and no surviving job members. The stopped store must pass integrity and foreign key checks.

### Reproduce the 400-work-order replay

Use `npm run eval:load -- --endurance`. Each round tests a duplicate submission, pause and resume, one real browser check and nine note inspections. The driver restarts the service after round 20. Replaying the last request must return its previous objective with zero new calls. The complete series expects 1,653 local requests, including 13 injected HTTP 429 responses.

Compare native heap allocation, committed memory, SQLite bytes, thread and handle counts within each service lifetime. Review idle samples and integrity checks at both stops. Smoke, endurance and day runs print a separate journal path under `.dev/studio-client/tmp`. This journal contains timings and resource counters and survives test profile cleanup.

### Interpret a day-long replay

Run `npm run eval:load -- --day` only on a machine that can stay awake for the full test. It schedules ten orders every five minutes, observes ten idle minutes after the first round and restarts the service and browser at the six-hour boundary. A complete workload needs at least 240 rounds and 24 elapsed hours.

Use `node evals/runners/assess.mjs <journal.jsonl>` to read current or archived journals. The [trend check](../../evals/scoring/replay.mjs) requires twelve consecutive half-hour intervals, each with at least three samples taken after all work finishes. Gaps over 720 seconds, a changed process or missing required heap or browser-tree samples prevent a pass.

| Exit | Meaning |
| --- | --- |
| 0 | Both workload and resource checks passed. |
| 1 | Sustained private memory growth was observed. Inspect allocation sources before concluding that a leak exists. |
| 2 | Read the reason. The sample may be incomplete, short or inconclusive. |

### Check two Studio windows

The [two-window workload](../../tests/benchmarks/studio.mjs) verifies the installed bundle and runtime before and after measurement. One window opens 481 messages and an 80,000-line diff. A second handles 20 read-only work orders across five workspaces. The driver holds five model replies during 24 trusted clicks, then verifies all results. Report display refresh and frame intervals alongside the 60 ms expansion and 100 ms detail P95 thresholds. Every click must produce exactly one HTTP 200 detail read for the selected task. An instruction lookup or a loading heading cannot stand in for the requested detail. The windows run offscreen. Foreground interaction is a separate check.

## Compare coding results

`node evals/runners/coding.mjs list` shows six small projects. The opt-in `run` operation requires a loopback service, model reference, fresh work directory, label, conditions and new output file. It can incur provider charges. The [native grader](../../evals/native/src/grade.rs) executes a separate oracle inside a read-only Windows sandbox. Changed protected files, missing outcomes and unconfirmed cancellation remain visible. Use `compare` only for complete reports with matching models, conditions and trial sets.

Use `npm run eval:room -- --direct` for the [direct comparison](results.md). The separate `npm run eval:room -- sundial-0123a` scenario asks HyperAgent to dispatch a capacity-based booking task to a named directory. Both commands only print text. For a live comparison, use independent empty workspaces and fresh sessions. Keep the task text and permissions fixed. Record actual model, harness, duration, tool success, billed token counts, cache reads, delivery evidence and manual interventions. Separate an autonomous completion from a formal verdict.

### Inspect one recorded run

Run `node evals/runners/metrics.mjs --database <file> --run-id <id>` on an authorized local evaluation database. The [exporter](../../evals/runners/metrics.mjs) opens a read-only transaction for that run and its child attempts. Output covers usage, overlapping waits, tool and process outcomes, the first verdict and the current review. Missing counts remain unknown. The cache fraction requires complete provider input and cache-read counts.

A malformed file revision is rejected before dispatch. Count the rejection once as a failed tool attempt, with no file change or process execution. Current receipts mark invalid arguments explicitly. For older schema refusals, the exporter requires a matching failed attempt with the same invocation, tool name and call ID and no dispatched operation.

For independent observations append `--independent-checks <file.json>`. The file must be at most 64 KiB, use `zeek.independent-checks/1` and match the run, generation and review digest. Use distinct check IDs and record only observed outcomes. These observations do not modify the service verdict.

[Windows stability](stability.md) · [Meeting-room results](results.md) · [Multi-warehouse inventory trial](stock.md) · [Astra paired retest](stock-astra.md) · [Goal and Sol follow-up](stock-closure.md)

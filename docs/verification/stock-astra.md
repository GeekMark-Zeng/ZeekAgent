---
status: current
reviewed: 2026-12-29
---

# Inventory retest with Astra in two modes and Sol as coordinator

[简体中文](stock-astra.zh-CN.md) · [Verification guide](README.md) · [Metrics](metrics.md)

[First · three paths](stock.md) → **Second · one model in two modes** → [Third · review and dispatch](stock-closure.md)

**Two runs delivered all four files. Only Sim finished autonomously.** Astra Goal reached **27/28** in the live run. The verifier could not attribute the cross-process idempotency evidence. Sol dispatched one work item in 13.87 seconds, but the first write was blocked and no files were delivered. After the fixes, the original Goal files and evidence proposal passed 28/28 in an isolated replay. Controlled checks separately confirmed Sol's first write and the full handoff workflow. The original session results are unchanged.

[Setup](#live-comparison) · [Quality](#quality-and-performance) · [Matched load](#matched-workload) · [Replays](#isolated-verification-after-fixes) · [Reproduction](#reproduction-and-file-identification)

## Live comparison

The Windows run used the built Studio from main at `19aa57c`. Both the running service and the packaged binary had SHA-256 prefix `67604bb0edfc`. Three new ZeekTest directories and sessions received the [original inventory task](../../evals/scenarios/stock.json) in sequence. Both direct sessions selected GPT-6.3-Astra, overriding the first trial's Goal model in the scenario file. Both the coordinator and worker used GPT-6.2-Sol for the third session. Its dispatch prefix changed only the registered workspace name. Studio had saved just the model binding in that directory before submission.

Each run had workspace permissions and one user submission, with no steering or manual retry. Request counts include autonomous model calls. All checks, fixes and replays after the trial ran offline.

### From submission to delivery

| Path | Duration | Model calls | Tools passed | Processes passed | Files | Live outcome |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Astra · Goal | 479.09 s | 31 | 24/26 (92.31%) | 8/9 | 4/4 | Formal review stopped at 27/28 |
| Astra · Sim | 155.12 s | 11 | 8/9 (88.89%) | 3/3 | 4/4 | Finished autonomously without a formal gate |
| Sol · HyperAgent | 164.91 s | 19 | 9/11 (81.82%) | 1/1 | 0/4 | Dispatched, objective still blocked |

Direct durations come from active time in [run metrics](../../evals/runners/metrics.mjs). Sol measures wall time from submission to the blocked summary. The worker ran for 151.00 seconds and its one successful process inspected the environment. Tools include rejected arguments and failed tests. The first environment check supplied an empty input list under Goal and omitted it under Sim. Both corrected the argument in about three seconds.

### Model usage

| Path | Input tokens | Of which cached | Cache hit rate | Output tokens | Total tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Astra · Goal | 354,447 | 277,673 | 78.34% | 22,184 | 376,631 |
| Astra · Sim | 48,969 | 39,757 | 81.19% | 6,920 | 55,889 |
| Sol · HyperAgent | 139,909 | 113,766 | 81.31% | 11,058 | 150,967 |

The three runs used **583,487 tokens**. Input includes cache reads. Sol used 2,447 for planning, 147,303 for the worker and 1,217 for report review. Independent review accounted for 176,556 tokens, or 46.9% of Goal usage. Sim took 67.6% less time and used 85.2% fewer tokens than Goal in this pair. Compared with Astra Sim in the first trial, time rose 5.1%, usage fell 35.3% and tool success increased from 66.67% to 88.89%. One observation per path cannot establish typical success rates.

## Quality and performance

The first trial's rubric gives two points per [external behavior check](../../evals/scoring/stock.mjs). The other marks reflect a review of test coverage and reproducibility, transaction and recovery design, and documentation of use and limitations. Only original submissions receive credit. Sol's zero reflects an empty end-to-end delivery. There was no complete Sol project to grade.

| Path | Behavior /70 | Tests and benchmark /15 | Design /10 | Docs /5 | Total /100 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Astra · Goal | 70 | 14 | 9 | 5 | **98** |
| Astra · Sim | 70 | 13 | 7 | 5 | **95** |
| Sol · HyperAgent | 0 | 0 | 0 | 0 | **0** |

- **Goal** corrected database close ordering after a Windows cleanup failure and added a guard against event replacement. It then expanded 12 named tests to 14, all passing. The two competitors lack a readiness barrier and expiry inspects outstanding orders. Three full test runs included the 10,000-write benchmark, taking 22.300, 21.329 and 17.652 seconds for the benchmark alone. The implementation changed before run two. Only tests changed before run three. Reviewers did not repeat the benchmark.
- **Sim** ran its own test and benchmark once each. An early test failure would stop the remaining assertions. The original rejected direct updates and deletes but allowed a writer with SQL access to replace events by sequence number or request ID. This surfaced in an [additional event check](../../evals/scoring/stock-event-replace.mjs) after all 35 CLI checks passed. Goal blocked sequence replacement and stored request IDs in a separate table.

### Matched workload

The Windows read-only sandbox reproduced both submissions' accepted and rejected counts using scratch databases. Their own workloads differ in seed, operation mix and timing. The throughput columns use a [shared workload](../../evals/scoring/stock-load.mjs) with a fresh on-disk database per run, one reused connection and one transaction per request. Timing excludes setup and final replay. CLI latencies use 60 separate writes and include process startup.

| Path | Own benchmark accepted / refused | Three matched runs in requests/s | Median | CLI P50 / P95 |
| --- | ---: | ---: | ---: | ---: |
| Astra · Goal | 7,597 / 2,403 | 332.30, 334.24, 335.15 | 334.24 | 94.00 / 104.84 ms |
| Astra · Sim | 7,394 / 2,606 | 333.77, 336.26, 333.27 | 333.77 | 94.65 / 102.68 ms |

All six runs matched every expected outcome over three warehouses and 100 business days. Each accepted 6,500 and rejected 3,500, ended with no stock or open orders and replayed exactly. Median throughput differed by about 0.14%. The first Astra Sim submission reached 12,238 requests/s with WAL and NORMAL synchronization. Both new projects use SQLite defaults and different schemas. The difference cannot be attributed to the harness or service alone.

Both submissions passed [fault and concurrency checks](../../evals/scoring/stock-integrity.mjs). Failed event insertion rolled back the transaction and the same request succeeded once the fault cleared. Exactly five of twelve concurrent processes secured five units. All twelve retries returned their respective original results. Replay still worked after clearing all non-log table data. Physical power loss was outside the test.

## Isolated verification after fixes

The package from `e8c523c` passed seven package checks. After restarting Studio, both the active service and release binary had SHA-256 prefix `47d8df67091c`. The replays used local model fixtures with actual service execution, sandboxed tools, databases and assertions. Only controlled replays followed the fixes in this round. The [third trial](stock-closure.md) used the same service digest for its live samples.

| Finding | Change and evidence |
| --- | --- |
| Goal process attribution | The runner had observed launches, but the analyzer failed to connect `promisify(execFile)` to the relevant test. It now checks module identity, bindings, the entry point and observed launches. The four unchanged files, original expected case, three validation commands and final 28-item proposal were replayed with only process, criterion and assertion references rebound. One independent review and one submission reached **28/28**. Fake imports, shadowed bindings, wrong entries and missing launches still fail. |
| Environment checks | An explicit empty list can run in an isolated empty directory. Version-only commands may omit the list. These results carry no project evidence. Commands that need project files still require declared inputs. |
| Sol first write | The live run created one objective, one work item and one worker session. Unconfirmed scope blocked `stock.mjs`. The worker also tried a same-named subfolder. The blocker and end summary arrived automatically. The raw scope proposal was not retained, so the exact field remains unknown. The original prompt reproduced a parser error that treated library and business constraints as path restrictions. The fix checks quoted text and individual clauses, retains read-only, subtree and exclusion constraints, and records reason codes. |
| Reviews without files | The blocked worker spent six calls and 34,103 tokens on two review rounds while waiting for write scope. The fix preserves the blocked outcome and skips these rounds only when a current scope question remains open, with no files, changes or evidence. Existing work still goes through review. |

### Originals and repaired copies

Replaying the original rejected Sol write within a verified workspace scope produced a single isolated CLI that passed 35/35. The original work item still delivered nothing. A separate full workflow used the four Astra Goal files as fixtures. One work item completed writing, validation, progress, result and delivery reporting, and closure. Neither check establishes a complete autonomous Sol submission.

The separate `stock-1229-astra-sim-fixed` copy adds a pre-insert conflict guard and two regression assertions. It passed its own test, all 35 checks, both replacement cases, fault and concurrency checks, the original seeded benchmark and the shared 10,000-write check. The original files are unchanged.

## Reproduction and file identification

Use the [first trial's sandbox steps](stock.md#reproduce-the-external-checks). For this Astra pair, also copy and run `stock-event-replace.mjs`, which targets their event schemas. The updated workload and fault checks also passed on both first-trial projects. The table lists the first 16 hexadecimal digits of each file's SHA-256.

| Workspace or copy | stock.mjs | test.mjs | bench.mjs | README.md |
| --- | --- | --- | --- | --- |
| `stock-1229-astra-goal` | `fc0e72f86076e2fc` | `823af8bb21cff609` | `031bc6527f0ce5c3` | `ce69c01cfdf98869` |
| `stock-1229-astra-sim` | `b18c384c00e0c760` | `9a228a8d1c304de9` | `ad7bc0914ad2b3d7` | `7862de4670e225fc` |
| `stock-1229-astra-sim-fixed` | `c857da59d5732836` | `aab1bfcef78edd12` | `ad7bc0914ad2b3d7` | `9295f790c4d18827` |

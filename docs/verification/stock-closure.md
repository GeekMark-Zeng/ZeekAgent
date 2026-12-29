---
status: current
reviewed: 2026-12-30
---

# Inventory retest with Astra Goal and Sol dispatch

[简体中文](stock-closure.zh-CN.md) · [Verification guide](README.md) · [Metrics](metrics.md)

[First · three paths](stock.md) → [Second · one model in two modes](stock-astra.md) → **Third · review and dispatch** → [Fourth · three direct sessions](harness-runtime.md)

**Astra Goal completed 28/28 autonomously. Sol dispatched one work item and delivered all four files. Its live session stopped at 27/28.** Both models fixed a real precision defect after the first review. Sol lacked evidence for one cross-process check. Following the service fixes, an isolated replay of the original files and proposal passed 28/28. The historical verdict stands.

[Setup](#two-live-assignments) · [Quality](#from-self-tests-to-delivered-quality) · [Matched load](#performance-under-matched-conditions) · [Replays](#service-fixes-and-isolated-checks) · [Reproduction](#reproduction-and-identification)

## Two live assignments

Windows Studio ran the build from `4a680d2`. The active server and release binary shared SHA-256 prefix `47d8df67091c`. Each run started in a fresh session and empty ZeekTest directory. We sent the [original task](../../evals/scenarios/stock.json) once per run, sequentially. The direct session used GPT-6.3-Astra in standard mode with Goal enabled, overriding the initial model in the scenario file. Dispatch retained the original prefix, changing only the registered workspace name. Both the coordinator and worker used GPT-6.2-Sol. The only file present before dispatch was the model binding written by Studio.

Both runs used workspace write access in the trusted local environment. Neither received follow-up guidance or a manual retry. With one sample per path, both delivered the implementation, tests, benchmark and README. One completed formal acceptance automatically. These samples cannot establish a long-term success rate.

### From submission to delivery

| Live path | Time | Model requests | Tools passed | Processes passed | Self-tests | Formal review |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Astra · Goal | 467.94 s | 28 | 25/26 (96.15%) | 8/9 | 14/14 | 24/28 → 28/28 |
| Sol · HyperAgent | 570.58 s | 31 | 31/34 (91.18%) | 8/11 | 11/11 | 24/28 → 27/28 |

The direct session uses active time from [run metrics](../../evals/runners/metrics.mjs). Sol uses wall time from submission to the blocked summary. Dispatch took 13.73 s and the worker was active for 556.82 s. Tool counts include failed tests and probes that identified genuine defects. Neither run had tool argument rejections. The review column starts at the first substantive verdict.

### Model usage

| Live path | Input tokens | Cached input | Hit rate | Output tokens | Total tokens |
| --- | ---: | ---: | ---: | ---: | ---: |
| Astra · Goal | 316,295 | 242,646 | 76.72% | 23,068 | **339,363** |
| Sol · HyperAgent | 601,666 | 503,347 | 83.66% | 34,463 | **636,129** |

The combined total was **975,492 tokens**. Input already includes cache reads. Sol used one planning call (2,436) and 30 worker calls (633,693). The worker sent two explicit reports. The conversation showed milestones, review findings, repairs and the final blockage. Relaying progress required no additional model call.

Compared with the [previous trial](stock-astra.md), Goal advanced from 27 to 28, used 2.3% less time and 9.9% fewer tokens, gained 3.85 percentage points in tool success and lost 1.62 points in cache hits. Sol previously stopped at the first write (164.91 s, 150,967 tokens, 9/11 tools, 0/4 files). This trial included development and review, so comparing those costs alone would misstate the efficiency change.

## From self-tests to delivered quality

- **Astra** encountered a Windows lock during temporary database cleanup. After adjusting the connection close order, 13/13 tests passed. Independent review found that `1000000.00000000001` rounded to an integer and changed inventory. After a repair to raw numeric validation and a regression test, the second review passed all requirements.
- **Sol** initially passed 7/9 tests. Corrections to expiry and contention cases brought that to 9/9. Two review probes exposed decimal rounding and request ID collisions. After repair, 11/11 tests passed. The cross-process idempotency evidence was still incomplete. HyperAgent reported the blockage accurately and linked to the workspace session.

### Scores for the originals

The scoring rubric remains unchanged. Each [independent CLI check](../../evals/scoring/stock.mjs) earns two points. The other categories reflect manual assessment of coverage and reproducibility, transaction and recovery design, and instructions and limitations. Scores apply only to the original files.

| Submission | Behavior /70 | Tests and benchmark /15 | Design /10 | Docs /5 | Total /100 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Astra · Goal | 70 | 14 | 7 | 5 | **96** |
| Sol · HyperAgent | 70 | 15 | 9 | 5 | **99** |

### Gaps outside the project tests

Both passed 35/35 behavior checks and the [six new raw number checks](../../evals/scoring/stock-precision.mjs). The latter send JSON text directly to the CLI to exercise quantities, dates, repeat requests and a fraction sharing a request ID with a valid integer. Both Astra originals from the previous trial scored 0/6 on these additions. Their historical scores are unchanged.

In the [fault and contention checks](../../evals/scoring/stock-integrity.mjs), both rolled back failed event inserts and accepted the original request once the fault cleared. Exactly five of twelve competing processes secured five units. All twelve retries returned their original results. Replay rebuilt state after clearing all non-log tables. Physical power loss was outside the test.

Astra started two competing processes without a readiness barrier. An [extra event check](../../evals/scoring/stock-event-replace.mjs) showed that a direct SQLite writer could replace a log row using the same sequence or request ID. Normal CLI use did not reproduce this. A separate copy reproduced both conflicts before a pre-insert guard was added. The copy passed 16/16 self-tests, 35+6 checks, both replacement checks, fault and contention tests, the original benchmark and the shared workload. Sol's suite synchronizes competing processes and injects database faults. Its log rejects sequence replacement and stores request IDs separately. Expiry processing and in-memory replay still depend on historical volume.

## Performance under matched conditions

The original benchmarks have different seeds and operation mixes. Astra used `202604` with 9,862 accepted and 138 rejected in 22.553 s. Sol used `1592594985` with 7,448 accepted and 2,552 rejected in 18.386 s. Both final states matched event replay.

The [shared 10,000-request workload](../../evals/scoring/stock-load.mjs) opened a fresh disk database each time. One process reused the connection, with one transaction per request. Setup and final replay were excluded. All six runs matched every expected outcome across three warehouses and 100 business days, with 6,500 accepted, 3,500 rejected, empty closing stock and open orders, and identical replay. Separate CLI latency samples covered 60 writes including process startup.

| Submission | Throughput in three runs, requests/s | Median | CLI P50 / P95 |
| --- | ---: | ---: | ---: |
| Astra · Goal | 340.46, 344.98, 344.89 | **344.89** | 92.48 / 96.70 ms |
| Sol · HyperAgent | 327.94, 332.80, 328.57 | **328.57** | 102.67 / 107.07 ms |

## Service fixes and isolated checks

The final server at `753b0c0` passed seven Windows package checks and 18 compatibility checks for Goal, dispatch and environment probes. After Studio restarted, the active server and release binary both had SHA-256 prefix `dd469d1c2c6f`. These isolated replays used scripted model responses with real tools, sandboxing, database operations and assertions. No further paid calls were made. See [verification design](../architecture/verification.md).

### Why Sol missed the last item

1. The last live test run recorded 144 managed processes and zero usable launch references. The old analyzer lost closures destructured from a test factory. It could not bind them even with 137 real launch records in a separate reproduction. It now resolves immutable bindings and aliases by lexical scope, while checking actual execution, entry points, call counts and shadowing.
2. A separate Windows reproduction showed the observer discarding all records when a PID was recycled after exit. The live session did not retain the underlying sequence of PIDs, so reuse in that session remains unconfirmed. A prior exit and a strictly later creation time are now required. Ambiguous ownership still fails. Eight successive runs each captured 137 genuine launches from 144 managed processes.
3. The replay used Sol's four original files, final 28-item proposal, four file reads and both original validation commands. Only evidence references were rebound to the new run. Three relevant tests each proved at least two real launches. A single submission passed **28/28**, one work item sent result and delivery reports, and the isolated objective completed. A repeat check confirmed this path. The live verdict remains **27/28**.

### Which measurements were redundant

Astra ran its benchmark twice with different product code. Sol ran five times. The first three `node bench.mjs` invocations shared identical measurement inputs. The latter two cost 38.155 s combined. A product change justified a new measurement. The last invocation used `node --test bench.mjs`, a different command, and ran separately.

The old logic rejected reports with counts by operation and mistook an order ID uniqueness rule for a ban on reusing measurements. One non-empty level of nonnegative integer counters is now allowed. A traceable timing source and independent top-level metrics are still required. Business identifier constraints and explicit fresh measurement requests are evaluated separately.

A local replay used the same Sol script and changed only an unrelated test. Three identical requests went from three executions to one execution and two references to the same process and output. This replay exercised reuse only. It did not establish acceptance. Live and replay environments used different Node.js versions. The original elapsed time still includes the 38.155 s.

## Reproduction and identification

Follow the [first trial's sandbox instructions](stock.md#reproduce-the-external-checks) and additionally stage and run `stock-precision.mjs` and `stock-event-replace.mjs`. The table shows the first 16 characters of each SHA-256 digest. Full digests matched the corresponding scoring copies.

| Workspace or copy | stock.mjs | test.mjs | bench.mjs | README.md |
| --- | --- | --- | --- | --- |
| `stock-1229b-astra-goal` | `04bd6fa6100c6b14` | `924ad8ccb969eea6` | `6f54cafb19248d23` | `297311450cba74be` |
| `stock-1229b-sol-hyper` | `05ed93d64869e2ba` | `b57849f349e0c506` | `e033770c3a5ac300` | `91c9967f80bb8dd8` |
| `stock-1229b-astra-goal-fixed` | `e34770a5ba3cc1e4` | `55106c753147eecb` | `6f54cafb19248d23` | `700294817faf16cc` |

---
status: current
reviewed: 2026-12-29
---

# Multi-warehouse inventory trial

[简体中文](stock.zh-CN.md) · [Verification guide](README.md) · [Metrics](metrics.md)

**First · three paths** → [Second · one model in two modes](stock-astra.md) → [Third · review and dispatch](stock-closure.md)

**Two of three runs** delivered all four files. Both submissions passed all 35 external checks. Terra stopped at 26/28 in formal review. Sol issued no work item. Astra finished autonomously in Sim.

[Setup](#windows-setup) · [Quality](#scores-for-the-original-submissions) · [Matched load](#performance-and-reliability) · [Replays](#changes-and-verification) · [Reproduction](#reproduce-the-external-checks)

## Windows setup

The production build came from the primary working tree at `b90edfd`. All seven package checks passed with `npm run desktop:pack`. Studio started with `npm run desktop:run` using the built renderer and the same native service bytes as the distribution, with SHA-256 prefix `31dc894fc21d`. Each workspace started empty. Only the Sol workspace received a local model binding through Settings. The runs used workspace write permission and ran sequentially. Each conversation received one original message, with no steering or manual retry.

The [shared task](../../evals/scenarios/stock.json) specified an offline Node.js and SQLite CLI. It covered lot allocation by expiry and identifier, transfers, whole-order reservation and expiry, shipment, release, idempotency, immutable event replay, concurrent contention and 10,000 seeded mixed writes. The coordinator message added the designated workspace, one work item and reporting expectations.

### From submission to delivery

| Model and route | Time | Model requests | Tools passed | Processes passed | Files | Recorded outcome |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| GPT-6.1-Terra · Goal | 417.57 s | 26 | 29/31 (93.55%) | 11/12 | 4/4 | Formal review blocked at 26/28 |
| GPT-6.2-Sol · HyperAgent | 14.26 s | 1 | — | — | 0/4 | Clarification, zero objectives and zero orders |
| GPT-6.3-Astra · Sim | 147.59 s | 13 | 8/12 (66.67%) | 3/4 | 4/4 | Autonomous completion, no formal review required |

[Run metrics](../../evals/runners/metrics.mjs) count active time including automatic corrections and review. Sol has only elapsed coordinator request time. Tool totals include local argument refusals and failed tests. Terra and Astra both corrected their initial test failure. Terra also tried to read a private recovery snapshot. Astra omitted the validation input manifest once and had two edit argument refusals.

### Model usage

| Run | Input tokens | Cached input | Hit rate | Output tokens | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Terra | 285,079 | 229,532 | 80.52% | 28,399 | 313,478 |
| Sol | 1,373 | 0 | 0% | 1,092 | 2,465 |
| Astra | 78,682 | 67,036 | 85.20% | 7,695 | 86,377 |

Provider usage totaled **402,320 tokens**. Input includes cache reads. Astra used 64.7% less active time and 72.4% fewer tokens than Terra. One sample per combination, with both model and mode changing, cannot isolate either effect.

## Scores for the original submissions

Each external check carries two points. Tests and measurements reward reproducibility, coverage, failure localization and representative traffic. Implementation covers transactions, concurrency, recovery and scaling. Documentation covers commands, interfaces, observed results and limits. Offline supplements earn no points. Zero for Sol reflects the absence of a deliverable. Its development ability remains unmeasured.

| Run | Behavior /70 | Tests and load /15 | Implementation /10 | Docs /5 | Total /100 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Terra | 70 | 13 | 7 | 5 | **95** |
| Sol | 0 | 0 | 0 | 0 | **0** |
| Astra | 70 | 13 | 9 | 5 | **97** |

- **Terra** provided nine individually named tests. Most boundary checks called internal methods. A small lot pool produced frequent refusals late in the benchmark. Each request loads a full JSON snapshot and successful writes replace it, increasing work as lot and order histories grow.
- **Astra** provided relational constraints, incremental updates and synchronized two-process contention. Its mixed workload sustained more successful writes. One long test flow stops at the first failure. The README notes that WAL with NORMAL synchronization may lose recent commits during sudden power loss.

### Performance and reliability

SHA-256 checked copies ran in a read-only Windows sandbox with scratch databases. Rerunning both submissions reproduced their original acceptance and refusal counts. Their own benchmarks used different seeds, input distributions and operation mixes. The table uses three consecutive matched samples per submission and excludes later rechecks.

| Run | Original accepted / rejected | Shared workload, three runs in requests/s | Median | Fresh CLI P50 / P95 |
| --- | ---: | ---: | ---: | ---: |
| Terra | 2,158 / 7,842 | 922, 917, 972 | 922 | 101.89 / 110.14 ms |
| Astra | 9,401 / 599 | 12,238, 12,315, 10,052 | 12,238 | 96.14 / 116.10 ms |

The [shared load](../../evals/scoring/stock-load.mjs) uses one seed, three warehouses and 100 business days. Each sample opens a fresh disk database and reuses the connection. Timing excludes setup and final replay. All six runs matched every expected decision, with 6,500 successful writes, 3,500 refusals and no inventory or orders left at day 100. Replay matched the expected state. Astra's median was 13.3 times Terra's. Storage layout and synchronization differed. Fresh CLI latency includes process startup across 60 writes per submission and was much closer.

[Additional reliability probes](../../evals/scoring/stock-integrity.mjs) checked refusal of event updates and deletes, rollback after an injected event insert failure, reuse of the request after removing that fault, exactly five winners in a twelve-process race, identical results for all twelve retries and reconstruction after removing current state. Both passed. The fault simulation did not exercise physical power loss.

## Changes and verification

### A missing dispatch target

A fresh conversation offered a nonexistent current task. A rejected route and unclear intent produced the same question. The old build reproduced this symptom with the original task and that destination. No raw provider decision was retained, so the exact field in Sol's response is unknown. The service now offers available targets and records rejection reasons. A single matching order with a verbatim dispatch authorization can correct an unavailable current destination. A controlled replay produced one plan, one work item, one workspace session and both report kinds. The scripted workspace wrote four files and ran two validations. Missing review evidence still prevented closure. With automatic dispatch disabled, the service only recorded a plan.

### Write receipts and validation inputs

Workspace writes retain revision data and omit private recovery handles. Validation and workspace commands declare their input needs separately. Edits rejected before dispatch retain the prior visible revision. Offline playback confirmed that a corrected call can use it while the normal digest check remains active.

### Goal lacked citable assertions

The developer benchmarked once, then again after changing product code. Two reviewers ran the benchmark through the test runner and as a plain script. Neither run provided named assertions. CLI boundary probes also produced only process output. The service now looks for [missing execution evidence](../architecture/verification.md) before the first review. Authorization and review requirements remain in force. An isolated copy kept the product and benchmark scripts unchanged. A controlled response added two real CLI boundary tests and a named benchmark assertion to the test file. Both boundary tests have their own verified CLI launch records. A single readiness intervention and a single independent review passed all 28 items.

The corrected build at `5dca400` passed all seven package checks again, with server SHA-256 prefix `67604bb0edfc`. These replays used locally scripted provider responses and real tools, databases and checks. No further paid request occurred. The original verdicts remain unchanged.

## Reproduce the external checks

The first 16 digits of each original SHA-256 digest identify the version scored. After the rechecks all eight original files still matched the full digests of the evaluated copies.

| Workspace | stock.mjs | test.mjs | bench.mjs | README.md |
| --- | --- | --- | --- | --- |
| `stock-1228-terra-goal` | `7818a9a343527606` | `35304c8000036d4c` | `be1c312c1224b7d1` | `0d022ee21644a064` |
| `stock-1228-astra-sim` | `06cd56d17d429018` | `8dc2ab81f908f375` | `7b0f923985f9e5ff` | `83f21aa5a4a8b25a` |

1. Create one empty staging folder per submission under `.dev/studio-client/tmp`. Copy only the four deliverables and check their digests. Exclude credentials and workspace settings.
2. Copy the [behavior checks](../../evals/scoring/stock.mjs) as `audit-stock.mjs` to avoid replacing the submission's `stock.mjs`. Copy `stock-load.mjs`, `stock-integrity.mjs` and their [schema helper](../../evals/scoring/stock-schema.mjs) `stock-schema.mjs` to the same directory. The load requires a supported public interface. Database checks identify a unique ordinary table with `seq` and one payload column (`request`, `body` or `payload`). If the log is ambiguous or unsupported, stop and inspect the schema before judging the product.
3. Run `cargo build --locked --release -p zeekagent-eval --bin zeekagent-grade`. On Windows invoke `target/release/zeekagent-grade.exe --check <absolute-stage-path> <script-name>` for each check. Inspect the sandbox result, exit code and any failed cases.

[Compare with meeting-room results](results.md) · [Next, test both modes with Astra](stock-astra.md)

---
status: current
reviewed: 2026-12-30
---

# Reproduce Windows load and desktop latency

[简体中文](workloads.zh-CN.md) · [Handbook](../README.md) · [Verification guide](README.md)

These workloads use a local model simulator, an isolated database and a real Electron browser. They exercise the desktop host, service and store. See [coding metrics](metrics.md) to compare generated projects or [recorded stability results](stability.md) for previous measurements.

## Fix the conditions first

Prepare the [Windows x64 build environment](../guides/studio-development.md) and run the following commands from the repository root. A first installation and compilation may download dependencies.

~~~powershell
npm run prepare:sidecar
node evals/runners/runtime.mjs
~~~

Confirm the [runtime fingerprint](../../evals/runners/runtime.mjs) matches the checkout. Keep the code, bundle and host conditions fixed. Discard a sample if the manifest changes during measurement and record the reason. The [load runner](../../evals/runners/load.mjs) creates a separate test directory per trial.

## Choose one scenario

[Context](#compare-model-inputs) · [Saturation](#read-the-24-slot-run) · [400 orders](#reproduce-the-400-work-order-replay) · [Day run](#interpret-a-day-long-replay) · [Two windows](#check-two-studio-windows)

| Command | Required observations |
| --- | --- |
| `npm run eval:load` | Two objectives with 14 work orders each. Reach 24 active runs and 10 simultaneous model requests before releasing the first wave. Verify 28 independent result owners, two browser receipts, 142 model requests and one final notification per objective. |
| `npm run eval:load -- --smoke` | Run two ten-order rounds with one service restart, a contended writer, one rate-limit reply and no extra call during replay. |
| `npm run eval:load -- --endurance` | Exercise the full 400-order restart scenario below. |
| `npm run eval:load -- --day` | Opt into a full day of paced rounds and assess the final six hours. |
| `npm run eval:load -- --studio` | Exercise two installed Studio bundles in separate windows. Run `npm run desktop:pack` first. |
| `node evals/runners/context.mjs` | Inspect the initial standard catalog. Read 48 files in 12 batches in minimal mode and summarize those batches. Verify all 48 original results are still accessible. |

## Compare model inputs

Run the same [loopback driver](../../evals/runners/context.mjs) against each prepared runtime. It exercises the service through its public session API with generated notes, the same workspace grant and fixed model limits. Standard mode answers a greeting. In minimal mode the fixture calls four reads per response, discovers context management, inspects the groups and submits a single summary. The driver checks both order and retention. This measures service behavior when asked to summarize. It cannot tell us whether a real model will choose to do so.

Compare `tool_bytes` and `message_bytes` in the first and last requests, then their totals. The numbers are UTF-8 JSON byte counts for those two fields. System messages are already included in messages. The counters exclude title and scope requests. `summary_records` counts projected summaries. `projections_with_reuse` counts projections with a validated history prefix. Use [recorded provider usage](metrics.md) for tokens and cache reads.

## Read the 24-slot run

In the [concurrency driver](../../tests/benchmarks/workload.mjs), 24 counts active runs, 28 counts all work orders across two objectives and 10 counts simultaneous model requests awaiting a response. Verify that both concurrency limits were reached together in the first wave before interpreting throughput and latency.

The 24-slot trial keeps the 120-second workload deadline, 200-second driver deadline and eight-second HTTP timeout. For a comparison, alternate builds in at least three pairs, keep all failed attempts and use the median of the per-run P95 values. Record tool failures, timeouts and integrity failures separately.

Estimate batch throughput as 28 divided by each run's elapsed seconds. The clock starts before submission and stops when both objectives are observed complete. Polling every 200 ms limits precision. Compare build medians using `(candidate / baseline - 1) × 100%`. A difference between medians can differ from the change in any one pair. Keep the source fingerprint, the runtime manifest digest and the exit status for each run. Rebuilding identical sources can produce a new manifest. A change during a run invalidates that sample.

| Counter | Time interval |
| --- | --- |
| `claims` | Creation committed to first running event, one observation per order |
| `capacity` | Round trip for the capacity request from the Node driver |
| `writer_queue` | From scheduling the write, including waiting for queue space, until the writer begins acquiring the transaction |
| `sqlite_lock` | Beginning the immediate transaction until it has acquired the write lock |
| `business_transaction` | From lock acquisition through successful commit |
| `commit` | The final commit within that transaction |
| `event_loop` and `desktop` | Event loop delays in the Node driver and the Electron browser host respectively |

The [single writer](../../adapters/storage/native/src/writer.rs) serializes transactions. Multiple callers can wait simultaneously. To estimate cumulative work before commit, subtract `commit.total_ms` from `business_transaction.total_ms` within the same sample. Do not add commit time twice, subtract percentiles or interpret summed queue times as elapsed time. [Counters](../../adapters/storage/native/src/measurements.rs) record committed writes, and the driver rejects dropped write samples.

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

The [two-window driver](../../tests/benchmarks/studio.mjs) checks the package and runtime before and after measurement. One window opens 481 messages and an 80,000-line diff. The other handles 20 read-only work orders from five workspaces. The driver holds five model replies during 24 trusted clicks, releases them and verifies all orders.

| Check | Requirement |
| --- | --- |
| Panel expansion | P95 ≤ 60 ms. Also record refresh rate, frame intervals and when content reached the page |
| Visible detail | P95 ≤ 100 ms. Match both the selected order and its objective |
| Each click | One successful HTTP 200 detail read for that order. A heading, loading state or instruction query is insufficient |

The driver runs offscreen. Check [foreground interaction](README.md#validate-the-real-desktop) before release. The [two-window results](stability.md#desktop-responsiveness) distinguish DOM updates from confirmed visibility after a paint opportunity.

---
status: current
reviewed: 2026-12-30
---

# Windows stability checks

[简体中文](stability.zh-CN.md) · [Handbook](../README.md) · [Verification guide](README.md)

Read the [reproduction guide](workloads.md) before comparing a build. Use the same hardware, workload, concurrency, timeouts and model simulator. These checks do not spend a provider quota.

[Runtime comparison](#harness-comparison-on-29-december) · [Saturation](#native-windows-package-27-december) · [Earlier pairs](#earlier-paired-runs) · [Restart and memory](#durability-and-memory) · [Desktop](#desktop-responsiveness) · [Six runs](#28-december--six-runs-on-the-final-archive)

| Question | Observed on this Windows host |
| --- | --- |
| How did the [runtime changes](harness-runtime.md) affect load? | Both valid pairs finished 28/28. Elapsed time fell by 22.0% and 20.3%. A third complete pair is missing |
| Does a saturated run finish? | All three runs on 27 December finished 28/28 work orders. Median duration was 5.45 s |
| Does a restart prevent repeated execution? | 400/400 orders completed. Resubmitting the last request added no model calls. Short runs cannot exclude day-long memory growth |
| Did both windows meet their targets? | On 28 December the medians of six P95 measurements were **61.75 ms** to expand and **61.8 ms** to show details. Expansion exceeded 60 ms. Detail was within 100 ms |

## Harness comparison on 29 December

These two alternating pairs are **preliminary**. The [workload guide](workloads.md) requires at least three complete pairs for a version comparison. Each usable run reached 24 active work orders and 10 simultaneous model requests, verified 28/28 results and both browser receipts, and made 142 loopback model calls. HTTP, job and driver timeouts remained 8, 120 and 200 seconds. The baseline was `71dd316` (runtime `157270a73538`). The candidate used the `1def0c7` runtime (`25073c92eb48`) before the subsequent restart-evidence fix.

| Run | Elapsed | Claim P95 | Writer queue P95 | Service peak | Group peak |
| --- | ---: | ---: | ---: | ---: | ---: |
| Baseline A | 5.46 s | 58.43 ms | 118.93 ms | 116.55 MiB | 1,710.91 MiB |
| Candidate A | 4.26 s | 44.08 ms | 104.98 ms | 112.67 MiB | 1,670.19 MiB |
| Baseline B | 5.17 s | 50.04 ms | 107.05 ms | 119.11 MiB | 1,705.55 MiB |
| Candidate B | 4.12 s | 39.93 ms | 89.50 ms | 116.82 MiB | 1,676.08 MiB |

Elapsed time fell by 22.0% and 20.3%. Each run recorded 1,031 transactions. Aggregate business transaction durations fell from 4.84 to 3.74 s and from 4.42 to 3.61 s. That sum covers overlapping operations and cannot be subtracted from elapsed time. These observations do not isolate one change or rule out a long-run leak.

The first baseline attempt and a diagnostic reproduction stopped during Chromium preparation. An isolated source copy lacked the developer-only SDK installation. Restoring its pinned dependencies allowed the unchanged baseline to run. The [browser worker](../../tests/client/helpers/browser-host-entry.ts) now resolves the packaged SDK. A separate screenshot check passed without that local installation. One unmatched candidate run completed in 4.32 s. It is excluded from the pairs.

### Windows interaction after the runtime changes

Both the first candidate and the subsequent service fix reached a two-frame expansion P95 of **62.3 ms**, above the 60 ms target. Detail P95 was 62.4 ms against 100 ms. Each run verified 24/24 clicks and 20/20 work orders with 481 messages and an 80,000-row diff. With the service fix, shell and detail DOM commits took 9.0 and 10.9 ms at P95. Service wait was 3.41 ms. The 32 Hz display had a median idle frame of 31.3 ms. The [driver](../../tests/client/helpers/hyperagent-mixed-views.cjs) still waits for the following frame to confirm visibility. These are separate clocks. The desktop archive for both measurements was `ca565bd8aa27`, before the workspace Goal picker changed.

The later `cbcd095` archive (`b43fda5ef92c`) kept the timing rule. Expansion P95 was **62.2 ms**, detail P95 63.0 ms. All 24 clicks and 20 work orders matched. At P95 the shell was committed in 8.4 ms and detail in 10.2 ms. Service wait was 2.83 ms. At idle, frames were 31.1 ms apart at the median. A separate restart smoke verified 20/20 work orders in two rounds with 83 local calls, including one injected rate limit. Neither short test adds a 24-slot pair. The later checkpoint wording change was verified in the foreground.

## Saturated execution

Each round has two objectives, 14 orders per objective, 24 execution slots and ten concurrent model calls. The first wave must reach both concurrency thresholds. Acceptance requires 28 distinct completed work orders, two browser receipts, 142 local calls and one final notification per objective. The HTTP, business and driver deadlines are 8, 120 and 200 seconds.

### Native Windows package, 27 December

[Runtime fingerprint](../../evals/runners/runtime.mjs) `da5f0c1c2720`, Studio archive `a13222b6c401`. All three rounds reached 24 active runs and 10 simultaneous model requests. Each used 142 loopback requests and completed 28/28 orders. Time limits stayed at 8, 120 and 200 seconds.

| Round | Elapsed | Queue P95 | Claim P95 | Service peak | After release | Service + browser peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 5.23 s | 116.56 ms | 58.13 ms | 118.82 MiB | 114.93 MiB | 1,719.15 MiB |
| 2 | 5.58 s | 115.69 ms | 54.38 ms | 117.07 MiB | 113.74 MiB | 1,712.21 MiB |
| 3 | 5.45 s | 123.46 ms | 49.69 ms | 117.84 MiB | 114.15 MiB | 1,708.01 MiB |
| Median | **5.45 s** | **116.56 ms** | **54.38 ms** | **117.84 MiB** | **114.15 MiB** | **1,712.21 MiB** |

The separate screenshot task also completed, using five local responses. The comparison below used an earlier driver. Only the paired runs within that series support a direct comparison.

### Earlier paired runs

The last **historical paired series** from 26 December used three alternating pairs on one host, with 84/84 successful orders per build. These are the medians of the per-run measurements from the recorded `67dd6b8d719c` comparison.

| Historical sample | Elapsed | Queue P95 | Claim P95 | Service peak | After release | Service + browser peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 34.23 s | 649.10 ms | 851.22 ms | 398.22 MiB | 340.10 MiB | 2,019.58 MiB |
| Native | 4.76 s | 103.00 ms | 49.57 ms | 115.25 MiB | 106.00 MiB | 1,679.60 MiB |

The baseline counts individual lock acquisitions while the native service measures queued writes. Comparing these P95 values cannot attribute all of the difference to lock speed. The process tree may count shared pages more than once. This comparison is a reference for [release targets](../roadmap/core-service-rust-migration.md), not a measurement of arbitrary later builds.

## Durability and memory

`Run 20 rounds → stop and verify → restart and deduplicate → run 20 more rounds → verify again`

The [400-order replay](workloads.md#reproduce-the-400-work-order-replay) exercises duplicate submissions, pause, continuation, one restart, bounded rate limits and browser shutdown. A stopped database must satisfy integrity and foreign key checks. Unknown effects, extra provider calls during deduplication and surviving browsers invalidate the result.

Compare samples at the same phase within each service lifetime. Working set includes reserved capacity. Live heap, committed heap and database counters can overlap. Short runs can find a leak candidate but cannot exclude long-term growth. The [24-hour check](workloads.md#interpret-a-day-long-replay) remains separate.

**27 December sample**　All 400 orders finished. The 40 measured rounds totalled 119.02 seconds, excluding startup, shutdown and the restart. Of 1,653 local requests, 13 returned injected HTTP 429s. Resubmitting the last pre-restart request triggered zero new calls. Both integrity and foreign key checks passed.

| After releasing work | Working set | Live default heap | SQLite | Handles | Threads |
| --- | ---: | ---: | ---: | ---: | ---: |
| First process, 20 rounds | 127.18 MiB | 58.35 MiB | 11.37 MiB | 240 | 41 |
| Second process, 20 rounds | 128.70 MiB | 59.50 MiB | 11.89 MiB | 244 | 43 |

These are separate process lifetimes. The sample does not establish a daily leak rate.

## Desktop responsiveness

Use a packaged build for the two-window run. Record time until expansion and time until details render separately. Look at the full distribution, including missed clicks, and check whether background work finished. A faster service alone does not establish that the interface met its responsiveness target.

On 27 December the [two-window test](../../tests/benchmarks/studio.mjs) opened 481 messages and an 80,000-line diff alongside 20 read-only work orders in five workspaces. All tasks finished. All 24 trusted clicks reached the requested work item. One long frame was observed.

| Milestone after pointer input | P95 | Target |
| --- | ---: | --- |
| Panel updated in the document | 8.6 ms | Diagnostic |
| Requested content in the document | 12.7 ms | Diagnostic |
| Expansion after a rendering opportunity | **62.0 ms** | **Missed** ≤ 60 ms |
| Detail after a rendering opportunity | 62.1 ms | Passed ≤ 100 ms |

The display reported 32 Hz. Median idle frame spacing was 31.2 ms. The original gate waits for another frame after observing a visible panel, so two refresh intervals alone can cost about 62.5 ms on this desktop. A [separate observer](../../tests/client/helpers/hyperagent-mixed-views.cjs) times document updates without forcing layout. Those timings do not replace the original gate. The result for expansion remains open.

### 28 December · six runs on the final archive

On the same 32 Hz desktop, three runs of `a13222b6c401` preceded six runs of the fourth archive `05377dda9f2a` with native runtime `08e15263b63f`. Each value in the middle columns is the median of the per-run P95 measurements. These sequential samples cannot establish a speedup.

| Time from trusted input | Earlier, 3 runs | Final, 6 runs | Final target |
| --- | ---: | ---: | --- |
| Panel updated in the document | 7.8 ms | 7.7 ms | Diagnostic |
| Verified detail in the document | 8.7 ms | 9.25 ms | Diagnostic |
| Expansion after a rendering opportunity | 61.9 ms | **61.75 ms** | **Missed** ≤ 60 ms in all six |
| Detail after a rendering opportunity | 61.9 ms | **61.8 ms** | Passed ≤ 100 ms in all six |

The six expansion P95s were 61.8, 61.7, 62.0, 61.6, 61.3 and 61.9 ms. Across 144 clicks, the slowest document update for verified details took 14.8 ms. The first visible panel was observed at 34.6–36.4 ms at P95. The next observation still waits for a separate frame. Idle frames were about 31.2 ms apart. No long animation frames were recorded. CSS containment yielded no consistent benefit and was removed. The display settings, frame checks and thresholds were unchanged.

Each activation starts one shared read. The heading is available immediately, while links, instructions and controls depend on a matching task and objective. All 144 clicks returned exactly one matching successful detail request, including 24 reopens. All 120 background work orders completed. The [request observer](../../tests/client/helpers/hyperagent-mixed-timing.cjs) now uses a single host clock and counts overlapping waits once. Older request counts could miss reads due to clock skew. They cannot establish a reduction in traffic.

### Single saturation check on 28 December

A separate 24-slot check on this build completed 28/28 orders in 5.65 s. It reached 24 active runs and 10 concurrent model requests, with 142 loopback requests overall. Writer queue P95 was 124.71 ms and claim P95 was 51.30 ms. The service working set peaked at 120.67 MiB and measured 112.55 MiB after release. This is one run with the original timeouts.

[Native compatibility](rust-port.md) · [Real sessions](results.md)

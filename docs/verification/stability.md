---
status: current
reviewed: 2026-12-30
---

# Windows stability checks

[简体中文](stability.zh-CN.md) · [Handbook](../README.md) · [Verification guide](README.md)

Read the [reproduction guide](workloads.md) before comparing a build. Use the same hardware, workload, concurrency, timeouts and model simulator. These checks do not spend a provider quota.

[Runtime comparison](#harness-comparison-on-29-and-30-december) · [Saturation](#native-windows-package-27-december) · [Earlier pairs](#earlier-paired-runs) · [Restart and memory](#durability-and-memory) · [Desktop](#desktop-responsiveness) · [Six runs](#28-december--six-runs-on-the-final-archive)

| Question | Observed on this Windows host |
| --- | --- |
| How did the [runtime changes](harness-runtime.md) affect load? | Both builds completed 84/84 orders. Across three pairs the median fell from 5.21 to 4.26 s (−18.2%) |
| Does a saturated run finish? | All three runs on 27 December finished 28/28 work orders. Median duration was 5.45 s |
| Does a restart prevent repeated execution? | 400/400 orders completed. Resubmitting the last request added no model calls. Short runs cannot exclude day-long memory growth |
| Did both windows meet their targets? | On 28 December the medians of six P95 measurements were **61.75 ms** to expand and **61.8 ms** to show details. Expansion exceeded 60 ms. Detail was within 100 ms |

## Harness comparison on 29 and 30 December

**Each build completed 84/84 orders. The candidate was faster in all three pairs.** The same Windows host ran the baseline followed by the candidate in each pair. Elapsed time fell by 22.0%, 20.3% and 11.3% respectively. Both builds met all five [saturation targets](../roadmap/core-service-rust-migration.md#compare-builds-fairly). The separate two-window check follows below.

[Per-run counters and manifest digests](data/harness-24-2026-12-30.json) · [Reproduction and timing definitions](workloads.md#read-the-24-slot-run) · [Live model results](harness-runtime.md)

### Three-run medians

Compute P95 or P99 within each run, then take the median of the three values per build. Changes use values before display rounding. Estimated throughput is 28 orders divided by elapsed seconds per batch. Browser host event loop delay and foreground window expansion measure different events.

| Metric | Baseline | Candidate | Change |
| --- | ---: | ---: | ---: |
| Batch duration | 5.21 s | 4.26 s | −18.2% |
| Orders per second | 5.37 | 6.57 | +22.3% |
| Claim P95 | 50.04 ms | 44.08 ms | −11.9% |
| Writer queue P95 | 115.85 ms | 89.50 ms | −22.7% |
| Writer queue P99 | 128.37 ms | 97.83 ms | −23.8% |
| SQLite acquisition P95 | 0.033 ms | 0.025 ms | −24.2% |
| Write transaction P95 incl. commit | 9.597 ms | 8.523 ms | −11.2% |
| Commit P95 | 3.321 ms | 2.931 ms | −11.7% |
| Capacity request P95 | 30.22 ms | 20.65 ms | −31.7% |
| Driver event loop P95 | 14.12 ms | 14.18 ms | +0.4% |
| Browser host event loop P95 | 14.08 ms | 14.21 ms | +0.9% |
| Service peak working set | 119.11 MiB | 113.77 MiB | −4.5% |
| Service after release | 113.96 MiB | 111.07 MiB | −2.5% |
| Service and browser peak | 1,710.91 MiB | 1,676.08 MiB | −2.0% |
| Peak including driver | 1,784.49 MiB | 1,749.01 MiB | −2.0% |
| Final live default heap | 54.70 MiB | 54.69 MiB | −0.01% |
| Final SQLite memory | 10.64 MiB | 10.53 MiB | −1.1% |

### Where time fell

Each run recorded 1,031 committed writes, or 3,093 per build, with zero dropped samples. Across three runs, cumulative transaction time fell from 13.774 to 11.081 seconds, measured at the [single writer](../../adapters/storage/native/src/writer.rs).

| Three-run total | Baseline | Candidate | Reduction |
| --- | ---: | ---: | ---: |
| Holding the write lock before commit | 9.962 s | 7.634 s | 2.328 s |
| Commit | 3.812 s | 3.447 s | 0.365 s |
| SQLite lock acquisition before processing | 52.462 ms | 38.283 ms | 14.179 ms |

**Processing before commit accounts for about 86.4% of the 2.693 seconds saved while holding the write lock.** The writer can start the next item sooner, consistent with lower queue P95 in all three pairs. Queue waits can overlap across callers, so their sum cannot measure elapsed time saved. The comparison includes multiple runtime changes and cannot assign a causal share to each.

### Individual runs and variation

| Run | Elapsed | Claim P95 | Writer queue P95 | Service peak | Service and browser peak |
| --- | ---: | ---: | ---: | ---: | ---: |
| A · Baseline | 5.46 s | 58.43 ms | 118.93 ms | 116.55 MiB | 1,710.91 MiB |
| A · Candidate | 4.26 s | 44.08 ms | 104.98 ms | 112.67 MiB | 1,670.19 MiB |
| B · Baseline | 5.17 s | 50.04 ms | 107.05 ms | 119.11 MiB | 1,705.55 MiB |
| B · Candidate | 4.12 s | 39.93 ms | 89.50 ms | 116.82 MiB | 1,676.08 MiB |
| C · Baseline | 5.21 s | 43.14 ms | 115.85 ms | 119.19 MiB | 1,712.34 MiB |
| C · Candidate | 4.62 s | 45.13 ms | 86.82 ms | 113.77 MiB | 1,707.68 MiB |

- **Two latency measures rose in C.** Claim P95 increased by 1.99 ms and capacity request P95 rose from 29.21 to 35.64 ms. Median claim time fell from 30.77 to 30.46 ms and the maximum fell from 53.20 to 50.86 ms. With 28 claims per run, the second slowest observation sets nearest-rank P95. Neither increase appeared in the first two pairs.
- **Peak memory and retention are separate.** The median service and browser peak fell by 34.83 MiB. Sampling produced 73 to 97 points per run with a maximum gap of 77.34 ms. Live default heap allocations at the end changed very little. Summed working sets can count shared pages more than once. A short run cannot rule out long-term leaks.

### Builds and checks

A and B ran on 29 December and C on 30 December. Baseline `71dd316` had runtime source fingerprint `157270a73538`. Candidate `1def0c7` had fingerprint `25073c92eb48`. C rebuilt the same sources, matching both fingerprints with new binary manifests. Each run retained its own manifest from start to finish. Both sides of C used the same corrected observer. The fix left both services, the browser and the [workload](../../tests/benchmarks/workload.mjs) unchanged. The later checkpoint build `e9513b3` is outside this comparison.

Each run submitted two objectives with 14 orders each. The first wave reached 24 active orders and 10 waiting model requests simultaneously. Each run made 142 local model requests. HTTP, workload and driver deadlines remained 8, 120 and 200 seconds. Across six runs the driver verified 168 orders, 852 loopback model calls, 12 browser receipts and 12 final notifications. Requirements, result ownership and reports matched. The six valid runs recorded zero tool failures, timeouts or database integrity failures. Browser cleanup and post-shutdown integrity and foreign key checks passed.

### Excluded attempts

- An initial baseline run and a diagnostic reproduction stopped during Chromium preparation. The isolated source copy lacked the separately installed development SDK. Restoring the pinned dependencies allowed the baseline to run. The current [browser worker](../../tests/client/helpers/browser-host-entry.ts) uses the packaged SDK. A 4.32-second candidate run lacked a matched baseline.
- On the first baseline attempt for C, the [Windows job list](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_process_id_list) reported 22 processes but returned 21 IDs. The [test observer](../../evals/native/src/windows_job.rs) asserted that these counts matched. Its exit also terminated the browser it owned. This attempt produced no complete timing and remains recorded as an observer failure.
- With `ae6bd8c`, incomplete membership cannot supply a sample. The [reader](../../tests/benchmarks/replay.mjs) resamples within the original three-second deadline without resubmitting orders. Shutdown requires a complete list with no remaining descendants. A missing ID cannot prove exit. Each build then completed one run to form pair C.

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

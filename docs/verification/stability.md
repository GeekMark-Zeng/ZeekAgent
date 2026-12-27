---
status: current
reviewed: 2026-12-27
---

# Windows stability checks

[简体中文](stability.zh-CN.md) · [Handbook](../README.md)

Read the [reproduction guide](README.md) before comparing a build. Use the same hardware, workload, concurrency, timeouts and model simulator. These checks do not spend a provider quota.

## Saturated execution

Each round has two objectives, 14 orders per objective, 24 execution slots and ten concurrent model calls. The first wave must reach both concurrency thresholds. Acceptance requires 28 distinct completed work orders, two browser receipts, 142 local calls and one final notification per objective. The HTTP, business and driver deadlines are 8, 120 and 200 seconds.

The last **historical paired series** from 26 December used three alternating pairs on one host, with 84/84 successful orders per build. These are the medians of the per-run measurements from the recorded `67dd6b8d719c` comparison.

| Historical sample | Elapsed | Queue P95 | Claim P95 | Service peak | After release | Service + browser peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 34.23 s | 649.10 ms | 851.22 ms | 398.22 MiB | 340.10 MiB | 2,019.58 MiB |
| Native | 4.76 s | 103.00 ms | 49.57 ms | 115.25 MiB | 106.00 MiB | 1,679.60 MiB |

The baseline counts individual lock acquisitions while the native service measures queued writes. Comparing these P95 values cannot attribute all of the difference to lock speed. The process tree may count shared pages more than once. This comparison is a reference for [release targets](../roadmap/core-service-rust-migration.md), not a measurement of arbitrary later builds.

## Durability and memory

`Run 20 rounds → stop and verify → restart and deduplicate → run 20 more rounds → verify again`

The [400-order replay](README.md#reproduce-the-400-work-order-replay) exercises duplicate submissions, pause, continuation, one restart, bounded rate limits and browser shutdown. A stopped database must satisfy integrity and foreign key checks. Unknown effects, extra provider calls during deduplication and surviving browsers invalidate the result.

Compare samples at the same phase within each service lifetime. Working set includes reserved capacity. Live heap, committed heap and database counters can overlap. Short runs can find a leak candidate but cannot exclude long-term growth. The [24-hour check](README.md#interpret-a-day-long-replay) remains separate.

## Desktop responsiveness

Use a packaged build for the two-window run. Record time until expansion and time until details render separately. Look at the full distribution, including missed clicks, and check whether background work finished. A faster service alone does not establish that the interface met its responsiveness target.

[Native compatibility](rust-port.md) · [Real sessions](results.md)

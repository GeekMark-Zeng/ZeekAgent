---
status: current
reviewed: 2026-12-20
---

# Windows stability checks

[简体中文](stability.zh-CN.md) · [Run the checks](README.md) · [Meeting-room results](results.md)

The Windows build at `4fb003d` opened the existing ZeekTest session. The original final reply linked to the correct work order. The seven retained checkpoints included step 15 and all eight blocked items with their explanations. Opening `test_benchmark.py` from history and switching to `sundial.py` from the delivery kept the selected file when changing the diff scope. The daily database still had 61 workspaces, 174 sessions, 244 runs and 24,768 attempts after shutdown.

## What the evidence supports

- **Existing goal**　The final record stays open at 11/19. Replaying the three reports with their original snapshots and previously validated receipt provenance gave 17/17, 16/17 and 17/19 for coverage. The last reviewer withheld two claims about starting from scratch. The rebuilt environment correctly refused direct reuse of the old process receipts. No new paid task or retrospective acceptance was issued.
- **Isolation**　A different workspace received neither a snapshot ID nor check statuses. The receipt gate rejected a different generation, owner or snapshot. Changing a file digest or omitting a file removed the four-file creation trace. An absent check remains missing even when the list of reports is empty.
- **Recovery**　A rejected verdict cannot authorize an unchanged rerun on its own. A missing citation on current evidence goes to read-only collection before a writable repair. A real failure still needs repair and current evidence. See [verification decisions](../architecture/verification.md).

## When a history reader pauses

A listing previously held the checkpoint connection across each yield. A queued checkpoint writer could then hold the shared writer while waiting for that connection. One read-only WAL connection per service now keeps the list, payloads and pending writes on the same snapshot. The [writer-order regression](../../tests/persistence/test_checkpoint_writer_order.py) pauses the reader while the original records are deleted, then checks the previous snapshot and the next fresh listing.

In a controlled test using the packaged runtime, the reader paused for about 500 ms. A new checkpoint started first and an independent write followed 20 ms later. The two configurations alternated on one temporary database. Medians are for eight trials per configuration.

| Connection used by the reader | Checkpoint write | Other business write | Both finished before resuming |
| --- | ---: | ---: | ---: |
| Shared with writer | 514.15 ms | 488.14 ms | 0/8 |
| Read-only | 0.84 ms | 1.70 ms | 8/8 |

## Saturated execution

Each `npm run eval:load` round used two objectives, 28 independent work orders, 24 execution slots, ten concurrent model calls, 142 local requests and the original 120/200 s deadlines. Each objective needed one final notification and its own evidence. The table shows medians of three rounds, including the median of each round's P95.

| Sample | Seconds per round | Median | CPU | Writer wait P95 | Run claim P95 | Peak working set |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Historical `2f327a6` | 40.22 / 39.41 / 39.24 | 39.41 s | 56.75 s | 714.51 ms | 1,047.60 ms | 390.04 MiB |
| Before splitting reads | 41.93 / 40.39 / 41.72 | 41.72 s | 59.36 s | 815.88 ms | 1,113.91 ms | 407.37 MiB |
| Final | 41.63 / 40.85 / 41.25 | 41.25 s | 59.05 s | 859.21 ms | 971.19 ms | 403.86 MiB |

All 168 work orders in the two new series passed. Final desktop P95 was 14.14 ms. The released working set was 341.09 MiB. Claims were faster but writer wait increased. The historical series was collected at a different time. These measurements support the improvement for paused readers only.

A separate instrumented round recorded 3,874 writer acquisitions and 33.38 seconds of total hold time. The 2,072 checkpoint operations occupied 6.90 seconds, model registration and result recording another 5.97 seconds. Full garbage collections overlapped the writer for 1.79 seconds. The new query for incomplete delivery reasons never ran in these successful deliveries. Writer ordering, lease validation and commit boundaries stayed in place.

## Restart and memory

The [40-board replay](README.md#reproduce-the-400-work-order-replay) finished 400/400 work orders in 638.25 seconds. Each board exercised duplicate submission, pause and resume, browser execution, verification and one final notification. Thirteen rounds contended with an independent SQLite writer and encountered an injected rate limit. The service restarted after board 20 and recognized the preceding submission. Idle samples added no model requests. The verification ran alongside other isolated tests for part of its duration, so elapsed time is informational. Both stops passed SQLite integrity and foreign key checks and left zero browser processes.

| Sample in the same Python process | Private memory | Live native heap | Committed heap | SQLite |
| --- | ---: | ---: | ---: | ---: |
| Board 1 | 339.34 MiB | 123.04 MiB | 154.42 MiB | 26.97 MiB |
| Board 20 | 407.50 MiB | 144.57 MiB | 213.42 MiB | 42.42 MiB |
| First stop | 346.18 MiB | 97.74 MiB | 212.34 MiB | 0 |
| Board 40 | 410.69 MiB | 140.95 MiB | 221.86 MiB | 39.34 MiB |
| Final stop | 356.82 MiB | 93.72 MiB | 217.85 MiB | 0 |

These counters overlap. SQLite tracks the entire test process. The final stop follows a diagnostic Python collection and a native heap trim. The live heap fell between boards 20 and 40 while committed space grew. The short run shows retained capacity and no steady increase in live allocations over that interval. Only the separate 24-hour test can qualify the long-term trend.

## Native regressions

- The six-worker offline CoreService suite passed 7,621 cases with 1,254 skips and 12 warnings. Subsequent changes used focused regressions. The Windows bundle matched all 1,641 Python source files. Four package and 16 sidecar checks passed.
- Twelve Windows handoff and browser cases passed, including stale upstream versions, unconsumed transfers, revoked access, restart, a check that never started and missing reload evidence. Four had first stopped in a test helper that omitted the standard tool mode. Their original assertions passed after correcting the calls.
- Two Studio windows shared the same service. Twenty read-only work orders in five workspaces passed while the other window displayed 481 messages and an 80,000-row diff. For 24 clicks the panel opened in 61.7 ms at P95, within the 200 ms target. Details loaded in 154.5 ms at P95, with one 347.8 ms sample. The configured output limit stayed at 128,000 tokens.

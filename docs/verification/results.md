---
status: current
reviewed: 2026-12-19
---

# A meeting-room booking system

[简体中文](results.zh-CN.md) · [Handbook](../README.md)

## Target architecture evaluation · 2026-12-19

A Windows production build sent the [original task](../../evals/scenarios/meeting-room.json) through HyperAgent to ZeekTest with only the directory name changed. Both roles used OpenAI `gpt-6.1-terra` with minimal workspace execution, workspace write access and ordinary verification. The new sample used an empty `sundial-1219f` directory, one workspace confirmation, one objective and one work order. Workspace defaults were restored after dispatch. No follow-up messages or manual retries were used.

| Sample | Elapsed | Tools OK | Rereads | Repair phases | Reported tokens | Cached input | Formally passed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1219e · previous | 17m22s | 77/78 | 8 | 3 | 2,114,658 | 33.48% | 18/20 |
| 1219f · `b43e6bf` | 11m25s | 68/68 | 11 | 2 | 1,088,157 | 28.36% | 12/20 |

Time includes the confirmation. The total includes 1,988 coordinator tokens. Rereads match caller, source, range and content. Cache share is for workspace input only. Eight of nine child processes succeeded. One diagnostic probe initially failed when a SQLite connection remained open on Windows and was automatically corrected. Tool success alone does not establish process or acceptance success. The previous run overlapped offline tests and created the directory on first write. One sample each cannot establish causality.

- **Conversation and delivery.** Without refreshing, Studio reported four changed files around second 251 and seven open checks around second 376, matching the first 11/18 review. Two similar workspace reports followed. The final message correctly reported incomplete acceptance. Its link opened the workspace session, where the latest checkpoint showed 12 passed and eight blocked. The seeded measurement recorded 10,000 successes in 22.277 s, 448.90/s excluding CLI startup. The prior workload recorded 466.76/s with a different implementation.
- **Evidence mismatch.** A helper appended keyword options to a fixed CLI command. The previous analyzer lost the prefix and missed six real interactions. Transaction recovery and source scope were also blocked in the final report. The final bundled verifier replayed two independent reports read-only against their own snapshots, processes and stderr. Each bound 13 named tests. Behavior coverage changed from 11/18 to 17/18 and from 13/19 to 19/19. The first still lacked a source binding. Only behavior coverage was replayed. The original main verdict is intact and there was no further paid request.
- **Independent audit.** The original passed 13 functional tests, 1,100 operations with 1,100 retries, 110 day queries, four-table comparison after restart and 50 two-process races. Fullwidth and Arabic-Indic years bypassed string-based conflict checks, allowing duplicate bookings. The last possible date could not be queried. A separate corrected copy requires ASCII digits and uses the inclusive last minute of the day. All 15 tests and the independent checks passed on that copy. The original workspace and recorded score are intact.

### 24 concurrent runs after the architecture change

Two independent objectives with 14 work orders each shared 24 run slots and 10 model slots on one Windows machine. Each series used three fresh directories of matching length and the original 120 s business and 200 s process deadlines. All rounds reached 24/10 with 142 local model requests and exactly one terminal notification per objective. No paid run overlapped this replay.

| Version | Seconds per run | Median | Writer P95 | Claim P95 | Peak working set | Passed |
| --- | --- | --- | --- | --- | --- | --- |
| `7f02a05` | 41.50 / 38.11 / 38.21 | 38.21 s | 699.81 ms | 1163.84 ms | 381.31 MiB | 84/84 |
| Migrated, before path and inventory changes | 51.10 / 50.16 / 50.93 | 50.93 s | 951.58 ms | 1453.30 ms | 380.89 MiB | 84/84 |
| `ccf3bec` | 51.37 / 49.19 / 49.42 | 49.42 s | 880.76 ms | 1266.36 ms | 399.66 MiB | 84/84 |
| After final CLI fix | 48.36 / 49.15 / 47.46 | 48.36 s | 969.40 ms | 1280.35 ms | 397.09 MiB | 84/84 |

P95 and memory columns are medians of the three per-run statistics. Median elapsed time rose 26.6% from baseline. Core CPU time rose from 55.70 to 68.80 seconds. Each run still made 140 in-task model calls and 84 tool calls. Median full collections remained at 15 and median writer acquisitions rose from 3,874 to 3,904. Common samples included SQLite operations, path resolution, Git and executable discovery. Removing repeated resolution and sharing concurrent inventory probes reduced some waits. A regression remains. The sequential series cannot identify the full cause. Working set after release fell from 340.91 to 338.59 MiB. Short runs cannot exclude long-term leaks.

### Regression and desktop checks

- **Kernel and service.** The offline suite initially passed 7,419, skipped 1,250 and failed 23. SDK lock paths and stale snapshots after same-size, same-timestamp overwrites were corrected. The failed cases passed in targeted reruns at unchanged concurrency. A 1,000-item replan stop took 301.74 ms initially and 125.77 ms on recheck under the original 300 ms threshold. Focused path, inventory and isolation checks passed 128 and skipped one.
- **Client and host.** The client initially passed 1,654, skipped 70, failed one and had three collection failures. After correcting asset paths and text, all 67 tests in the four affected files passed. Follow-up extraction checks passed 376 and skipped four. Windows native windows, Chromium focus and browser dialogs received separate checks. Targeted reruns do not count as a second full run.
- **Production build.** All four Windows package checks passed. A clean profile started and closed. The existing profile initially failed when both the SDK path and Python patch version changed. `b43e6bf` verified the relocated interpreter under exclusive locks with rollback on failure. Both installed manifests retained their hashes. The existing workspace, session and seven historical checkpoints were readable. The database format stayed unchanged. All 144 CLI receipt and coverage checks passed after the CLI fix. Repackaging, Windows startup, shutdown and offline evidence replay succeeded.

## Historical comparisons

On 2026-12-19, three Windows runs used OpenAI `gpt-6.1-terra`, minimal workspace execution, ordinary verification and a new directory each. The task required a Python and SQLite CLI, documentation, tests, event replay, concurrent booking and a 10,000-operation measurement.

| Sample | Elapsed | Tool results | Repeat reads | Repairs | Tokens | Cached input | Passed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1219a | 18m 46s | 58/58 | 7 | 2 | 1,389,586 | 30.82% | 6/19 |
| 1219b | 16m 22s | 61/61 | 8 | 2 | 1,147,373 | 27.73% | 18/20 |
| 1219c | 09m 57s | 39/39 | 0 | 0 | 897,420 | 18.12% | 20/20 |

Elapsed includes confirmation. Repeats require the same actor, source, range and content. Cached share covers workspace inputs. The coordinator reported no cache breakdown. Check counts differed between runs. Each sample represents one attempt.

#### Findings from 1219c

- Build `2cf24a7` delivered without manual retry. At 234 s the conversation showed four changed files. At 338 s it reported one unresolved check. Both updates came from recorded events with no extra model call.
- Both reviews ran. One evidence recovery ran. Five of six validation commands exited zero. The extra failed command exposed an open SQLite handle. The original benchmark ran twice on identical inputs, taking 21.533 and 21.392 seconds.
- The original passed 1,100 reference operations and 50 two-process races. It failed eight rejected-key cases and the maximum date query. A separate corrected copy passed these, 17 functional tests and one benchmark. A fresh sample using the same independent load measured 463.28 operations/s versus 494.30 for 1219b.
- After the run, the evidence gate retained missing passage positions and required separate retry evidence. Replaying the original result gave 19 passed and one blocked. The corrected CLI passed the targeted checks. The original grade is unchanged. Later samples below used the updated gate.

[Verification policy](../architecture/verification.md) · [Measurement reuse](../../adapters/engines/langgraph/verification/sim_measurements.py)

### Desktop comparison after the six-stage refactor

On Windows production build `270d05e`, each new sample had a separate conversation, one submission and one workspace confirmation. No extra messages or manual retries. Both used `gpt-6.1-terra` for coordination, workspace write access and ordinary verification.

| Sample | Effective workspace model and mode | Elapsed | Tools passed | Repairs | Known tokens | Workspace cache hits | Formally passed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1219c · previous | terra minimal | 9m 57s | 39/39 | 0 | 897,420 | 18.12% | 20/20 |
| 1219d | luna standard | 20m 19s | 51/52 | 2 | 2,635,418 | 70.27% | 21/27 |
| 1219e | terra minimal | 17m 22s | 77/78 | 3 | 2,114,658 | 33.48% | 18/20 |

Elapsed time includes confirmation through the last notification. Token sums include reported workspace and coordinator usage only. Cache hits divide workspace cached reads by input. Offline tests overlapped the live samples. The previous run started in an existing empty directory. Both new runs created their folders on first write. No outputs were reused. Different criteria, models, system load and directory states prevent attributing these differences to architecture or execution mode.

- **1219d** inherited the default workspace model. After automatic follow-up it lacked two README inspection receipts and four behavioral coverage entries. A last-day query overflowed while computing the next day.
- **1219e** used explicit workspace overrides restored after dispatch. Independent review caught a Unicode-digit time comparison defect. After automatic repair the task reported 13 functional tests passing and 466.76 operations/s for a seeded 10,000-booking run. Provenance and scope remained unproven. Studio correctly showed incomplete formal acceptance.
- **Independent checks** covered business refusal retries, conflict rollback, replay and two-process contention on both new CLIs. 1219e supports years 1000–9998. Chinese errors failed on CP1252 pipes in both originals. Separate copies corrected JSON output and the 1219d overflow. Neither original nor verdict was modified.

Follow-up build `0bd1242` distinguishes missing and existing empty paths under [review grants](../architecture/verification.md) and recognizes parent creation on first write. Replaying the 1219e baseline and both grants supplied the starting observation. One shell used the workspace root as input, which still prevents a complete scope claim. No retrospective pass or further paid run.

### Windows saturation comparison

Two groups of 14 work orders shared 24 run slots and 10 model slots. The business and process deadlines were 120 and 200 seconds. Each objective had to pass independently and emit exactly one final notification. Run `npm run eval:load` at the root. Each row contains three runs in the original project layout. Memory is the median of per-process peak working sets.

| Build and load | Seconds per run | Median | Median writer queue P95 | Peak working set | Passed |
| --- | --- | --- | --- | --- | --- |
| 5a41aeb · before | 39.03 / 41.90 / 45.46 | 41.90 s | 777.58 ms | 376.46 MiB | 84/84 |
| 270d05e · live task also running | 46.02 / 61.30 / 82.01 | 61.30 s | 1064.49 ms | 383.81 MiB | 84/84 |
| 0bd1242 · after live work and full regression | 45.08 / 44.36 / 44.50 | 44.50 s | 868.52 ms | 386.56 MiB | 84/84 |

All nine runs reached 24/10 with 142 local model requests. Final median elapsed time rose 6.2% and peak working set rose 10.10 MiB. Small samples and variable background load cannot demonstrate a speedup or rule out long-term leaks. A separate interleaved comparison using temporary copies stopped on the first old build. Its two browser tasks could not call the tool and 26 completed before the 120-second deadline. No paired estimate was obtained. Timeouts were unchanged.

The offline service suite passed 7,412 tests and skipped 1,254 with nine initial failures. Two directory tests inherited a Git ancestor and seven status waits timed out. All nine passed with the same six workers in a fresh directory outside the repository. The client suite passed 1,663 and skipped 70. Native tests passed 41 and skipped one. One exit timeout passed separately under the original eight-second limit. Follow-up provenance changes received focused tests and snapshot replay. The final unpacked build passed four package checks and a real startup and shutdown.

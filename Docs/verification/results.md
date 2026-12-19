---
status: current
reviewed: 2026-12-19
---

# A meeting-room booking system

[简体中文](results.zh-CN.md) · [Handbook](../README.md)

On 2026-12-19, three Windows runs used OpenAI `gpt-6.1-terra`, minimal workspace execution, ordinary verification and a new directory each. The task required a Python and SQLite CLI, documentation, tests, event replay, concurrent booking and a 10,000-operation measurement.

| Sample | Elapsed | Tool results | Repeat reads | Repairs | Tokens | Cached input | Passed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1219a | 18m 46s | 58/58 | 7 | 2 | 1,389,586 | 30.82% | 6/19 |
| 1219b | 16m 22s | 61/61 | 8 | 2 | 1,147,373 | 27.73% | 18/20 |
| 1219c | 09m 57s | 39/39 | 0 | 0 | 897,420 | 18.12% | 20/20 |

Elapsed includes confirmation. Repeats require the same actor, source, range and content. Cached share covers workspace inputs. The coordinator reported no cache breakdown. Check counts differed between runs. Each sample represents one attempt.

### Findings from 1219c

- Build `2cf24a7` delivered without manual retry. At 234 s the conversation showed four changed files. At 338 s it reported one unresolved check. Both updates came from recorded events with no extra model call.
- Both reviews ran. One evidence recovery ran. Five of six validation commands exited zero. The extra failed command exposed an open SQLite handle. The original benchmark ran twice on identical inputs, taking 21.533 and 21.392 seconds.
- The original passed 1,100 reference operations and 50 two-process races. It failed eight rejected-key cases and the maximum date query. A separate corrected copy passed these, 17 functional tests and one benchmark. A fresh sample using the same independent load measured 463.28 operations/s versus 494.30 for 1219b.
- After the run, the evidence gate retained missing passage positions and required separate retry evidence. Replaying the original result gave 19 passed and one blocked. The corrected CLI passed the targeted checks. The original grade is unchanged. Later samples below used the updated gate.

[Verification policy](../architecture/verification.md) · [Measurement reuse](../../CoreService/src/modules/agent/internal/verification/sim_measurements.py)

## Desktop comparison after the six-stage refactor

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

## Windows saturation comparison

Two groups of 14 work orders shared 24 run slots and 10 model slots. The business and process deadlines were 120 and 200 seconds. Each objective had to pass independently and emit exactly one final notification. Run `npm run eval:load` at the root. Each row contains three runs in the original project layout. Memory is the median of per-process peak working sets.

| Build and load | Seconds per run | Median | Median writer queue P95 | Peak working set | Passed |
| --- | --- | --- | --- | --- | --- |
| 5a41aeb · before | 39.03 / 41.90 / 45.46 | 41.90 s | 777.58 ms | 376.46 MiB | 84/84 |
| 270d05e · live task also running | 46.02 / 61.30 / 82.01 | 61.30 s | 1064.49 ms | 383.81 MiB | 84/84 |
| 0bd1242 · after live work and full regression | 45.08 / 44.36 / 44.50 | 44.50 s | 868.52 ms | 386.56 MiB | 84/84 |

All nine runs reached 24/10 with 142 local model requests. Final median elapsed time rose 6.2% and peak working set rose 10.10 MiB. Small samples and variable background load cannot demonstrate a speedup or rule out long-term leaks. A separate interleaved comparison using temporary copies stopped on the first old build. Its two browser tasks could not call the tool and 26 completed before the 120-second deadline. No paired estimate was obtained. Timeouts were unchanged.

The offline service suite passed 7,412 tests and skipped 1,254 with nine initial failures. Two directory tests inherited a Git ancestor and seven status waits timed out. All nine passed with the same six workers in a fresh directory outside the repository. The client suite passed 1,663 and skipped 70. Native tests passed 41 and skipped one. One exit timeout passed separately under the original eight-second limit. Follow-up provenance changes received focused tests and snapshot replay. The final unpacked build passed four package checks and a real startup and shutdown.

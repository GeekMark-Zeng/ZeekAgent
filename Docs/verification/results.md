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

### What the last run showed

- Build `2cf24a7` delivered without manual retry. At 234 s the conversation showed four changed files. At 338 s it reported one unresolved check. Both updates came from recorded events with no extra model call.
- Both reviews ran. One evidence recovery ran. Five of six validation commands exited zero. The extra failed command exposed an open SQLite handle. The original benchmark ran twice on identical inputs, taking 21.533 and 21.392 seconds.
- The original passed 1,100 reference operations and 50 two-process races. It failed eight rejected-key cases and the maximum date query. A separate corrected copy passed these, 17 functional tests and one benchmark. A fresh sample using the same independent load measured 463.28 operations/s versus 494.30 for 1219b.
- After the run, the evidence gate retained missing passage positions and required separate retry evidence. Replaying the original result gave 19 passed and one blocked. The corrected CLI passed the targeted checks. The original grade is unchanged. No second paid run established how the new gate performs end to end.

[Verification policy](../architecture/verification.md) · [Measurement reuse](../../CoreService/src/modules/agent/internal/verification/sim_measurements.py)

---
status: current
reviewed: 2026-12-30
---

# One inventory task in Standard, Goal and Sim

[简体中文](harness-runtime.zh-CN.md) · [Verification guide](README.md) · [Metrics](metrics.md) · [24 slots and two windows](stability.md#harness-comparison-on-29-and-30-december)

**All three projects delivered four files and passed the same 35 CLI checks.** Goal passed 28/28 in its first scored independent review. Standard stopped at 26/27 and was the only original to pass all six precision checks. Sim finished fastest with one agent.

[Live runs](#live-runs) · [Quality](#independent-checks-and-scores) · [Throughput](#project-performance-under-the-same-load) · [Request size](#what-changed-with-fixed-inputs) · [Repairs](#changes-and-offline-verification) · [Builds](#reproduction-and-builds)

## Live runs

Windows Studio ran the [original multi-warehouse inventory task](../../evals/scenarios/stock.json) in three fresh sessions and empty ZeekTest directories, sequentially. Each direct workspace session received the exact `prompt` once, with OpenAI GPT-6.3-Astra, default reasoning settings, workspace write access and trusted local execution. There was no HyperAgent dispatch, extra guidance or manual retry. All three stayed on generation 1. **There is one observation per mode.**

| Mode | Active seconds | Model requests | Tools passed | Processes passed | Project tests | Live outcome |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Standard | 432.94 | 23 | 25/27 (92.59%) | 7/9 | 9/9 | 23/27 → 26/27, missing restart evidence |
| Goal | 267.17 | 16 | 15/15 (100%) | 5/5 | 11/11 | 28/28 on the first scored review |
| Sim | 129.48 | 12 | 10/10 (100%) | 5/5 | 3/3 | Autonomous finish, no mandatory review |
| [Previous Goal](stock-closure.md) | 467.94 | 28 | 25/26 (96.15%) | 8/9 | 14/14 | 24/28 → 28/28 |
| [Previous Sim](stock-astra.md) | 155.12 | 11 | 8/9 (88.89%) | 3/3 | Passed | Autonomous finish |

The baseline uses recorded direct sessions with the same task and model. No comparable Standard session was available. No new run had a tool argument rejection. Standard had two nonzero exits. The first transfer test failed, and an independent probe reproduced fractional rounding. Both count in the denominator. In Standard and Goal, the initial request to collect references had no scored items and is excluded from the first verdict.

| Mode | Input tokens | Cached subset | Hit rate | Output tokens | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Standard | 221,499 | 165,319 | 74.64% | 20,312 | **241,811** |
| Goal | 121,808 | 93,729 | 76.95% | 14,524 | **136,332** |
| Sim | 68,713 | 59,180 | 86.13% | 7,332 | **76,045** |
| Previous Goal | 316,295 | 242,646 | 76.72% | 23,068 | 339,363 |
| Previous Sim | 48,969 | 39,757 | 81.19% | 6,920 | 55,889 |

The three new runs used **454,188 tokens** in total. Input includes cache reads. These are provider usage figures. Billing depends on pricing.

- **Goal** took 42.9% less time and used 59.8% fewer tokens. Of the 203,031 tokens saved, 121,679 belonged to a repair round absent this time, 47,064 to review and 34,288 to implementation. The previous pair of 10,000-write benchmarks ran for 52.74 seconds in total. This time a single benchmark took 3.92 seconds. The review missed a precision defect, so the skipped repair cannot count entirely as an efficiency gain.
- **Sim** took 16.5% less time and used 36.1% more tokens. Of the additional 20,156 tokens, 19,423 came from cache reads. Uncached input rose from 9,212 to 9,533 and output increased by 412. After its first test run the agent changed the implementation and ran the tests and benchmark again. The benchmark input digests differed. Both runs together took 1.98 seconds, compared with a single 32.80-second run previously. Different implementations prevent a causal estimate for the runtime alone.
- **Standard** made one change after self-testing and another after independent review. The first three benchmarks used three distinct inputs. The reviewer explicitly requested a fourth measurement on unchanged inputs, adding 19.16 seconds. See [measurement eligibility](../architecture/evidence.md#expensive-measurements) for the values a reference collector can use.

## Independent checks and scores

The [original rubric](stock.md#scores-for-the-original-submissions) awards two points per routine CLI behavior. The remaining points reflect human assessment of test coverage and reproducibility, transactions and recovery, documentation and limitations. Extra checks inform the assessment and are listed separately. **Repaired copies earn no extra points.**

| Original | Behavior /70 | Tests and benchmark /15 | Implementation /10 | Docs /5 | Total /100 | Raw numbers | Log replacement guards |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Standard | 70 | 14 | 9 | 5 | **98** | 6/6 | 2/2 |
| Goal | 70 | 13 | 6 | 5 | **94** | 0/6 | 0/2 |
| Sim | 70 | 12 | 8 | 5 | **95** | 0/6 | 2/2 |

**How could 28/28 miss a defect?** The cited tests covered limits, ordinary fractions and incorrect types. A raw JSON number such as `1000000.00000000001` loses its fraction during floating-point conversion. Goal and Sim checked integrality after conversion, affecting quantities, dates and request ID reuse. Standard used the original numeric spelling after its repair. [Six extra checks](../../evals/scoring/stock-precision.mjs) send the raw bytes. Previous Goal passed 6/6 and previous Sim passed 0/6. Their original overall scores were 96 and 95 respectively.

All three originals prevented ordinary updates and deletions. In the [separate-connection probe](../../evals/scoring/stock-event-replace.mjs), a conflicting sequence number or request ID could still replace a Goal event. Goal had enabled recursive triggers only on its own connection. This requires write access to the SQLite file. The CLI exposes no replace operation. Previous Goal had a similar gap.

All three passed [fault, contention and rebuild checks](../../evals/scoring/stock-integrity.mjs). A failed event insert rolled back the transaction. The same request succeeded after fault removal. Exactly five of twelve processes obtained stock, all twelve retries were stable and the log alone could rebuild state. The projects started two contenders without a shared start barrier. Sim grouped several behaviors into three tests, making downstream failures harder to locate. Replay cost grows with history. Physical power loss was outside the test.

## Project performance under the same load

The [common workload](../../evals/scoring/stock-load.mjs) creates a fresh temporary disk database per round in a read-only Windows project sandbox. One process keeps the connection open and runs one transaction per request. Each round covers three warehouses, 100 days, 6,500 successful writes and 3,500 refusals. All nine rounds matched each expected outcome and finished with empty inventory, no open orders and consistent replay. Timings exclude setup and final replay. CLI latency uses another 60 writes including process startup.

| Original | Own benchmark accepted / refused | Common rates, writes/s | Median | CLI P50 / P95 |
| --- | ---: | ---: | ---: | ---: |
| Standard | 7,696 / 2,304 | 402.69, 392.50, 404.49 | 402.69 | 71.95 / 94.43 ms |
| Goal | 7,552 / 2,448 | 2,614.59, 2,846.13, 2,885.14 | 2,846.13 | 89.26 / 98.15 ms |
| Sim | 8,058 / 1,942 | 16,686.42, 14,835.26, 18,056.07 | 16,686.42 | 69.88 / 78.39 ms |

All three projects ran their own benchmarks on Node.js 26.5.1. The Standard, Goal and Sim seeds were `20260301`, `20260101` and `20260601` respectively. The workloads differed, so the table uses only the common workload for throughput.

Standard used FULL synchronization, Goal used WAL with FULL and Sim used WAL with NORMAL. The designs differ in schema and durability choices. Previous Goal and Sim medians were 344.89 and 333.77 writes/s respectively. These rates measure the generated projects. They do not measure ZeekAgent throughput.

## What changed with fixed inputs

The same [loopback driver](../../evals/runners/context.mjs) compared `71dd316` with the final package `e9513b3`. Standard received one greeting. Sim read 48 notes in twelve batches, discovered and loaded the context tool, inspected the groups and summarized all twelve consecutive groups together. Both Sim runs made 16 model requests and retained all 48 original observations in history.

| Data sent to the local model | Previous | Final |
| --- | ---: | ---: |
| Standard initial tool count / definition bytes | 17 / 10,894 | 12 / 7,985 |
| Standard initial system message bytes | 576 | 576 |
| Sim initial tool count / definition bytes | 5 / 4,674 | 5 / 4,524 |
| Sim initial system message bytes | 804 | 484 |
| Copies of the same summary in the final Sim request | 12 | 1 |
| Final Sim message bytes | 10,547 | 4,586 |
| Cumulative Sim message / tool definition bytes | 883,418 / 76,680 | 872,429 / 74,280 |

Initial Standard tool definitions shrank by 26.7%. Final Sim messages shrank by 56.5%, but cumulative message size fell by only 1.2% because summarization happened last. Counts are serialized UTF-8 bytes. Message totals include system messages. In the final package, 13/16 projections reused history after content, visibility and authorization checks.

**The live model made different choices.** None of the three sessions called `manage_context` or triggered automatic archiving. Local history was reused in 14/23 Standard, 8/16 Goal and 10/12 Sim projections. This saves repeated server work. It does not predict provider cache hits or token savings.

## Changes and offline verification

| Phase | Change | Boundary checked |
| --- | --- | --- |
| A · Context | Emit one summary for a contiguous segment and invalidate stale references on revision changes. Align memory scope and repeated failure detection | Originals remain recoverable and pinned groups stay protected. Identical failures activate protection while changed inputs can proceed |
| B · Instructions and receipts | Shorten persistent [Sim instructions](../architecture/minimal.md) and separate trusted rules from reference data. Keep both ends of long output with a link to the original | Only unambiguous repeated quotes can be shortened. Complete receipts remain available to authorized readers |
| C · Tools and execution | Show child controls on demand, retire temporary tools after three settled idle batches, wake parents on changes and share context selection across actors | Revalidate scope, lease and input changes. A proposal cannot load and use a new tool at once |
| D · Field findings | Tighten named test inputs, separate reference collection from scored reviews, flag missing launches earlier, add optional source probes and checkpoint reasons | Reviewers must obtain their own evidence. Summaries and probes award no credit. A single Sim agent still decides when to finish |

### Why Standard stopped at 26/27

The original passed only a relative script name to child processes. A child can run in a different working directory. Windows cannot identify the product file from that name alone. The readiness check and final review also differed on whether two launches occurred in the same test. They now apply the same rule. Authorized reference collectors in ordinary review can see eligible measurement summaries. Explicit remeasurement and independent Goal checks keep their original restrictions.

After reproducing the gap in isolation, we changed only the test entry to `join(import.meta.dirname, 'stock.mjs')` and reran the affected tests. Rebinding the original proposal to fresh criteria and processes showed two actual launches. The benchmark ran once. **Offline replay passed 27/27** without changing the historical verdict or making another Astra request.

### Closing gaps in Goal and Sim

The Goal project’s suite used `const invoke = fixture(t)`, which returns a function directly. The analyzer previously missed these calls and now matches both to actual launches. Mutable, shadowed and unobserved calls remain ineligible. [Source probes](../architecture/evidence.md#optional-source-probes) only suggest checks for readable files whose contents match. In isolated replay, Goal received both precision and replacement suggestions. Sim received the precision suggestion. An independent reviewer saw suggestions only after reading the files itself. Withheld evidence still prevented approval. There is no new live sample showing whether the model will act on these suggestions.

The corrected Standard, Goal and Sim copies passed 9, 14 and 5 project tests respectively. Goal and Sim now validate raw numbers before conversion. Goal also checks unique keys before insertion. Goal and Sim passed the 35+6 checks, two replacement cases, fault and contention tests, their own benchmarks and the common workload. Copies remain separate from originals.

### Final desktop package

The three original sessions opened in Windows Studio with 37, 21 and 23 checkpoints. Expanding the blocked Standard item showed the verified reason about an unconfirmed CLI launch alongside the author's original evidence. Opening the diff for `test.mjs` and returning preserved step 36. Goal showed 28 criteria. Sim had no independent review phase. Existing clients receive no reasons by default.

In separate loopback sessions on this final build, all 27 passed items from the Standard replay matched the legacy response across pages of 11, 11 and 5 items. The simulated Goal reviewer deliberately withheld evidence. The run ended without approval despite the suggestions. All ten Sim checkpoints contained zero formal verdicts.

The full offline Rust suite after the cross-module changes passed 2,072 tests with 29 ignored. The compatibility suite passed 243 tests. Later changes used targeted regressions and package checks. The final binary and contract inventory matched 196 paths, 243 operations, 546 schemas and 42 event types. The [three 24-slot pairs](stability.md#harness-comparison-on-29-and-30-december) compared `71dd316` with `1def0c7`. Each build completed 84/84 orders and the median fell from 5.21 to 4.26 seconds. Both measured versions predate the checkpoint fix. Two-window expansion P95 was 62.2 ms against a 60 ms target.

## Reproduction and builds

Use separate copies with the [external checks](stock.md#reproduce-the-external-checks). See the [load guide](workloads.md) for environment and deadlines. Include `stock-precision.mjs` and `stock-event-replace.mjs` with the other scoring scripts. Run them separately against each isolated copy. Server hashes identify the first twelve SHA-256 digits of the executable.

| Scope | Code | Server hash | Evidence |
| --- | --- | --- | --- |
| Live Standard | `1def0c7` | `ae0515430e11` | Live session before the restart readiness fix |
| Live Goal and Sim | `7380f6a` | `eef05d91bd26` | After that fix, with Goal selected directly on its new draft |
| Source probe replay | `cbcd095` | `f0399c3549ca` | Real tools, loopback model and isolated copies |
| Final package | `e9513b3` | `ec3287449dfb` | Source fingerprint `c2a60a337a8f`, foreground checks, isolated replays and fixed inputs |

The workspaces share the prefix `stock-1229c-astra-`. Fixes between runs changed the build. The three live measurements span two binaries and were not repeated on the final one.

| Workspace suffix | `stock.mjs` | `bench.mjs` | `test.mjs` | `README.md` |
| --- | --- | --- | --- | --- |
| standard | `eb991a321eb31384` | `4b13c70f18219ed0` | `5db9116123689fda` | `ee1fbbf76ada4262` |
| goal | `2a3ea91c537591d1` | `ec7c101f23945c15` | `d6d18370fac37f56` | `a476c628398ae1f7` |
| sim | `b63e40e2d64c61e3` | `979e685cbd4b65a2` | `29f56093b9e4bdee` | `29ec2828b01b9b29` |

These are SHA-256 prefixes of the original files. The separate local archive `stock-1229c-repairs.zip` has SHA-256 `e6087f19a99b48194d31b7d6dafabc95af793324d6ef311a7fc7d5d84fc7b216`. It is excluded from the repository.

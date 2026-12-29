---
status: current
reviewed: 2026-12-29
---

# Compare two development runs

[简体中文](metrics.zh-CN.md) · [Handbook](../README.md)

A program can pass an external check while the service still lacks evidence to accept it. Record **delivered behavior, execution and formal verdicts** separately. Look at behavior and limitations before comparing time and usage.

## Read one observed result

In the [inventory follow-up](stock-closure.md), Astra Goal ran 14/14 project tests, passed 35/35 independent CLI checks and moved from 24/28 to 28/28 formal requirements. Each denominator answers a different question.

| Question | Inspect | Limit |
| --- | --- | --- |
| What did the author verify? | Project tests and execution receipts | Check whether the cases exercise the original boundaries |
| Does the submission work? | Behavior, fault checks, instructions and benchmarks on an isolated copy | A check covers only the scenarios exercised |
| Can the service confirm completion? | First and current verdicts with unmet requirements | Report repairs, independent reviews and subsequent offline replays separately |
| Did anyone intervene? | Added guidance, manual retries, approvals and setting changes | Preserve failed first samples too |

Sol also passed its tests and the external behavior checks, yet finished at 27/28 in the live run. The service could not bind cross-process evidence. The controlled replay reached 28/28 after a fix and establishes that path only. Mark formal acceptance as inapplicable for a self-directed Sim delivery. [Choose a mode](../architecture/execution.md)

## Set up a matched comparison

1. Record the build, effective model, mode, workspace permission and test conditions. Decide which factor to change. Give each sample a fresh session and empty workspace.
2. Keep the original wording, replacing only necessary workspace names. Time the first usable program, automated repairs, blockers and final reply. Show incomplete deliveries separately.
3. Record digests of the originals. Run identical checks on isolated copies. Separate built-in benchmarks from a common workload, checking seed, volume, conflict rate, transaction boundaries and timing interval.
4. Report counts, failures and individual outcomes. One sample cannot estimate a long-term success rate. Changing both model and mode also obscures their individual effects.

| Material | Command or file | Provider use |
| --- | --- | --- |
| [Meeting-room task](../../evals/scenarios/booking.json) | `npm run eval:room -- --direct` | Prints the direct-session prompt only |
| Capacity allocation in a named subdirectory | `npm run eval:room -- sundial-0123a` | Prints a different assignment prompt only |
| [Inventory task](../../evals/scenarios/stock.json) | Read the scenario and dispatch prefix | Local file only |
| [Six small projects](../../evals/runners/coding.mjs) | `node evals/runners/coding.mjs list` | Lists cases only |

Submitting a task or explicitly starting `coding.mjs run` can incur provider charges. The latter requires a loopback address, model reference, fresh working directory, version label, conditions and new output file. The [native grader](../../evals/native/src/grade.rs) runs in a read-only Windows sandbox and records protected-file changes, missing outcomes and unconfirmed cancellation. `compare` requires complete reports with matching models, conditions and trial sets.

## Read one recorded run

From the repository root, replace both placeholders with an authorized local evaluation database file and a run ID. Use Node.js with built-in `node:sqlite` support.

~~~powershell
node --experimental-sqlite evals/runners/metrics.mjs --database "<database-file>" --run-id "<run-id>"
~~~

The [exporter](../../evals/runners/metrics.mjs) reads the selected run in a read-only transaction and prints `zeek.evaluation/1`. It includes child attempts within that run. To measure a complete HyperAgent assignment, account for coordination and each work order separately, avoiding double counting.

| Metric | Interpretation |
| --- | --- |
| `harness_mode`, `current_formal.strategy` | Distinguish Standard from Sim. Goal uses Standard with a separate verification strategy. If no verdict is available, check the task settings |
| `active_elapsed_ms` | Service-recorded active duration. Measure wall time from submission to the coordinator’s summary separately |
| `time_excluding_model_wait` | Estimate time after deducting pre-output waits, only where they do not overlap other work. Inspect `coverage_complete` first |
| `tool_attempts`, `processes` | Give successes and total recorded attempts. A process must finish normally and exit with zero. Explain nonzero exits from negative probes |
| `tool_argument_rejections` | Invalid arguments can fail before execution. Count each recorded failure once. It provides no evidence of a file change or process launch |
| `first_formal_pass`, `current_formal` | Compare the first formal verdict with the current generation. If absent, check whether verification was required and completed |
| `steer_inputs` | Count of follow-up guidance during execution. Check approvals and manual retries separately |

A repair can replace an earlier report in the current phase. For a single acceptance report, [scored_reviews](../../evals/scoring/observations.mjs) follows the saved review rounds tied to the same generation, input revision and requirements. It checks the final version and snapshot first. A request to gather references without scored items is not a verdict. If the first review failed and the repair passed, `first_formal_pass` remains false. Missing or ambiguous history does not create a sequence of rounds.

The [wait estimator](../../evals/scoring/elapsed.mjs) merges overlapping intervals. For example, waits from seconds 0–4 and 2–5 overlap a tool working from 3–4. Their union spans five seconds, of which at most four can be deducted. Unknown intervals stay in the estimate.

## Why context size and usage differ

The [context view](../architecture/context.md) describes what the next request can see. `requests.input_estimates` estimates components such as instructions, conversation and tools. Multiple requests can send the same component. Add provider usage across calls.

- Inspect `complete` and `unknown_attempts` per counter in `tokens`. When reports are missing, `known_sum` covers only the known part. Estimates cannot establish billing.
- `cache_read_fraction` divides total cache reads by total input. It requires complete, non-estimated provider counters for every request, positive input and cache reads no higher than input. Leave missing values unknown.
- The inventory Goal sample used 316,295 input tokens including 242,646 cache reads, a 76.72% hit rate. Adding 23,068 output tokens gives 339,363 tokens. Sum the counters before computing the ratio. [Counting logic](../../evals/scoring/requests.mjs)

## Attach external checks

Optionally add `--independent-checks "<file.json>"`. Supply a UTF-8 file of at most 64 KiB in `zeek.independent-checks/1` format matching the current formal review’s run ID, generation and snapshot digest. Include 1–256 checks with distinct identifiers. Keep external results separate when there is no matching review.

The [observation contract](../../evals/scoring/observations.mjs) accepts `passed`, `failed` and `unknown`. Only failed checks may name a specific cause. Attaching observations leaves the database and formal verdict unchanged.

[Verification guide](README.md) · [Service load and desktop latency](workloads.md) · [Acceptance evidence](../architecture/evidence.md)

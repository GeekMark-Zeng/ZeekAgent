---
status: current
reviewed: 2026-12-27
---

# A meeting-room booking system

[简体中文](results.zh-CN.md) · [Handbook](../README.md) · [Stability and evidence replay](stability.md)

## Optional execution feedback · 27 December 2026

**One real run per build.** The Windows client sent the [original request](../../evals/scenarios/meeting-room.json) to OpenAI `gpt-6.1-terra` in a new conversation with an empty directory. Only the directory name changed. Both used the same ZeekTest registration, workspace write access and Sim v3. Each created one work item and one developer. No follow-up messages, manual retries, reviewer or formal verdict. The second run used `a47a844`. A later offline fix is listed separately.

| Observed | sundial-1227a | sundial-1227b |
| --- | ---: | ---: |
| Submit to workspace finish | 158.33 s | 180.25 s |
| Dispatch / workspace | 9.42 / 148.84 s | 9.40 / 170.79 s |
| First / last passing tests | 7 / 7 | 8 / 9 |
| Implementation / test edits after first check | 0 / 1 | 1 / 1 |
| Files / checkpoints | 4 / 23 | 4 / 27 |
| Successful tool calls | 10/10 | 13/13 |
| Successful processes | 3/3 | 4/4 |
| File reads / duplicate reads | 0 / 0 | 0 / 0 |
| Benchmark starts / repeated input captures | 1 / 0 | 2 / 0 |
| Total benchmark process time | 21.05 s | 44.85 s |
| Coordinator + workspace model requests | 1 + 12 | 1 + 13 |
| Workspace input / output tokens | 74,127 / 8,685 | 76,434 / 8,544 |
| Cached / uncached workspace input tokens | 61,891 / 12,236 | 63,534 / 12,900 |
| Cached share of workspace input | 83.49% | 83.12% |
| Total reported tokens including dispatch | 84,379 | 86,525 |

**What the agent chose.** After eight passing tests and a measurement, it changed date formatting to ISO serialization and added cases for year 1, invalid dates, noninteger counts, unchanged state after rejection and a valid next write. All nine passed. Both date encodings produced the same early year on this Windows host. This shows a proactive revision. The run had no failing product test to establish error-driven repair. HyperAgent displayed the result without a refresh. Its workspace link opened the full reply with the measured rate, entry point and limitations.

**Cost of the second measurement.** The script stayed identical. The implementation changed from `ddfa453` to `6db16f3`, so the captured inputs changed from `11eaa14b` to `1d2ba995`. All 10,000 attempts succeeded in each sample, at 445.24 and 455.12 requests/s. The last script time was 21.972 s. Benchmark processes including startup took 23.80 s more than in 1227a. Remaining elapsed time fell from 137.28 s to 135.40 s. Both scripts used seed 1227 but differed in room counts, capacities and booking lengths. These are separate runs, not a controlled benchmark of the runtime.

**Accounting.** The developer used 84,191 tokens, its restricted scope decision 787 and dispatch 1,547. This adds 2,146 tokens overall (+2.54%). Both runs listed two directories. The test suite ran twice with different inputs. The service recorded `not_required`, zero review requests and no additional summary or feedback calls.

**Independent CLI checks.** In disposable copies all nine tests, eight README commands and six concurrent process pairs passed. The checks covered capacity ties, leap-day crossings, midnight, rollback on a failed move, cancellation, idempotency, restoration and SQLite integrity. Source hashes were unchanged. Invalid dates, nonpositive values, oversized integers and excess time precision left no new events. This version accepts whole local seconds only. The previous version silently folded two sub-microsecond values together.

**Remaining issue in the delivered sample.** The README limits replay to trusted exports. Corrupting a nested `change` to null or an array printed an exception traceback, rolled back and allowed a clean replay. A null `request` or `result` was accepted and populated the target, preventing another import. An empty key or a sequence gap was rejected cleanly. The original sample and its history were preserved.

**Offline follow-up · `788ace5`.** Projecting the first eight-test version with the live build gave two suggestions about measurement code. Calls through an instance’s own methods lost their input origin. The updated [data flow](../../core/verification/native/src/advice/shapes.rs) follows the bound receiver and filters clock arithmetic and fixed calendar origins. A packaged service with a scripted local provider recalled only `sundial.py:57` after all eight tests passed. Changing one nested input reproduced `AttributeError` at that line in an isolated Python process. The driver verified rollback and a valid subsequent replay. The earlier 1227a sample retained both suggestions at lines 19 and 161. A [separate fixture](../../tests/compatibility/test_native_sim_guidance.py) checked a scripted edit and successful retest. No further paid request was made. This does not establish that Terra will act on the new feedback.

## Single-agent Sim on Windows · 27 December 2026

**One new conversation, one work item and one workspace agent.** Studio sent the [same task](../../evals/scenarios/meeting-room.json) once to OpenAI `gpt-6.1-terra`, changing only the empty directory to `sundial-1227a`. All three tasks used the same registered ZeekTest workspace and workspace write permission. There were no extra instructions or manual retries. The first two used Sim v2. The third used Sim v3 with no formal gate.

| Observation | 1226a | 1226b | 1227a |
| --- | ---: | ---: | ---: |
| Submit to workspace finish | 442.46 s | 690.24 s | **158.33 s** |
| Dispatch / workspace execution | 11.23 / 431.19 s | 9.81 / 680.38 s | 9.42 / 148.84 s |
| Delivered files / tests passing in the final suite | 5 / 5 | 4 / 8 | 4 / 7 |
| Formal review | Neither submission parsed | 9 of 14 passed | Skipped by design |
| Successful tool attempts | 32/34 | 45/48 | 10/10 |
| Successful command processes | 8/9 | 15/18 | 3/3 |
| Exact file rereads / reads | 5/10 | 8/15 | 0/0 |
| Benchmark starts / distinct input digests | 3/1 | 6/5 | 1/1 |
| Total benchmark process time / duplicate time | 67.58 / 44.44 s | 147.31 / 35.80 s | 21.05 / 0 s |
| Coordinator + workspace model requests | 1 + 31 | 1 + 37 | 1 + 12 |
| Workspace input / output tokens | 248,618 / 25,187 | 425,299 / 36,334 | 74,127 / 8,685 |
| Cached / uncached workspace input | 206,061 / 42,557 | 341,302 / 83,997 | 61,891 / 12,236 |
| Cached share of workspace input | 82.88% | 80.25% | 83.49% |
| Total tokens including dispatch | 275,331 | 463,233 | **84,379** |

**How it finished.** The agent inspected two directories, wrote the program and tests, ran all seven tests, measured 10,000 requests, wrote the Chinese README and strengthened cancellation replay, idempotency and calendar boundary tests. All seven passed again. The second run used changed test bytes. There was no failed product test, so this sample cannot establish spontaneous bug repair. A separate [offline case](../../tests/compatibility/test_native_autonomous.py) recorded a failed check, an edit and a successful rerun by one agent. The real task has 23 checkpoints, one `main_agent`, zero reviewer calls and a `not_required` disposition. HyperAgent automatically closed the objective, showed an excerpt with a working link and made no extra summarization call. There was no separate progress message before that reply.

**What changed.** Compared with 1226b, wall time fell 77.1% and total usage fell 81.8%. The previous run used 217,498 tokens in 15 review requests. The developer alone used 243,303 tokens then and 82,052 now. Its own cached share barely changed, from 84.08% to 84.21%. The new total also includes 760 tokens for a restricted scope request by the same agent and 1,567 for HyperAgent. The old developer already had 23/23 successful tools. Its reviewers had 22/25. A repeated read matches path, digest and line range. The new task had no file reads and two directory listings. A single different implementation with different review obligations cannot isolate a runtime speedup.

**Quality check outside the task.** In a disposable copy, the supplied seven tests and the README sequence passed. Separate CLI processes confirmed room selection, tie-breaking, leap-day and midnight boundaries, rejection without losing the original booking, retries of accepted and declined requests, cancellation, export and replay in a new database. Four pairs racing for one room had exactly one winner each. Two more pairs checked identical and conflicting requests with the same key. The original four files retained their hashes. These observations were never inserted into the run.

**Limits.** The benchmark used seed 1227 and a single process. All 10,000 attempts succeeded in 20.817 s, or 480.4 attempts/s. Process time above includes startup. Different seeds and workloads prevent a direct throughput comparison. The new program rejected oversized integers and invalid dates but silently merged timestamps ending in `.0000001Z` and `.0000009Z` under the same key. The previous program rejected excess precision. A manually malformed replay with a null request emitted a traceback and left zero events. The README limits replay to trusted, complete exports. The sample was left unchanged.

## Second Rust run · 26 December 2026

**The objective stayed open at 9/14.** Studio sent the [same request](../../evals/scenarios/meeting-room.json) once in a new conversation. Only the empty directory name changed to `sundial-1226b`. Both runs used OpenAI `gpt-6.1-terra`, minimal workspace execution, workspace write access, standard verification and one automatically dispatched work order. Neither received hints or a manual retry. The live run used runtime manifest `67dd6b8d719c`. Subsequent fixes were checked offline.

| Observation | 1226a | 1226b |
| --- | ---: | ---: |
| Send to terminal workspace state | 442.46 s | 690.24 s |
| Dispatch / worker | 11.23 / 431.19 s | 9.81 / 680.38 s |
| Files / passing bundled tests | 5 / 5 of 5 | 4 / 8 of 8 |
| Formal verification | Two unparsed submissions | 1/14 → 9/14 with a defect → 9/14 blocked |
| Automatic product repairs | 0 | 1 |
| Successful tools | 32/34 (94.12%) | 45/48 (93.75%) |
| Successful processes | 8/9 | 15/18 |
| Repeated reads / reads, same path, digest and lines | 5/10 | 8/15 |
| Benchmark runs / distinct closed inputs | 3 / 1 | 6 / 5 |
| Process time for all benchmarks / repeated inputs | 67.58 / 44.44 s | 147.31 / 35.80 s |
| Model requests, coordinator + workspace | 1 + 31 | 1 + 37 |
| Workspace input / output tokens | 248,618 / 25,187 | 425,299 / 36,334 |
| Cached workspace input | 206,061 (82.88%) | 341,302 (80.25%) |
| Uncached workspace input | 42,557 | 83,997 |
| Tokens including coordination | 275,331 | 463,233 |

Elapsed time rose 56.0% and token use rose 68.2%. The later worker made more checks and repaired an overflow on room capacity above the signed 64-bit limit. Two diagnostic scripts assumed all rejected CLI inputs returned JSON. A third overwrote a path variable. All 38 model requests succeeded. Studio reported the four changed files, evidence gaps, a defect under repair and the blocked outcome without separate reporting calls. These two different implementations cannot isolate runtime performance.

### What repeated

The six seed-1226 samples measured 482.7, 470.9, 445.0, 282.6, 453.5 and 433.0 attempts/s. Each accepted 10,000 attempts. The first run used a different workload with 25 refusals. Code and tests changed before samples 2 and 5. README changes alone affected samples 3 and 6 because each capture included the entire project directory. The final review required fresh execution.

Only samples 3 and 4 shared a full input digest. Two read-only collectors requested the same script with and without `-B`. The service required individual filenames and could only reference a developer measurement. The corrected Windows collector can cite sample 3, disclosing its original arguments and process ID. **35.80 s is the observed duplicate duration**, not a measured speedup on a new live run.

### Delivery and formal evidence

- On a temporary copy, separate CLI processes confirmed smallest-room allocation and ties, leap-day overnight queries, adjacency, rollback, retry after success or refusal with intervening changes, conflicting keys, cancellation and replay. Each of four concurrent pairs had one winner. Oversized integers, an invalid date and excessive fractional precision were rejected. For non-ASCII errors on a Windows pipe using CP1252, isolated Python needed `-X utf8` to preserve JSON. Malformed integer syntax produced the documented argument error on stderr.
- The final eight named tests had six with no verified CLI launch, one with one and one with at least two. The retry and restart checks lacked the required launches. Three other observations reused assertions for separate obligations. Separate probes did not amend the signed task.
- [Offline replay](rust-port.md#current-candidate) reproduced all three decisions and Markdown with the original bindings. The updated preflight spotted missing retries before review even though README was written after the suite. A reviewer can now cite the exact assigned ID and see launch counts per assertion. Submitted paraphrases, missing launches and duplicate assertions still fail. Automatic completion on the revised build remains untested with a live model.

## First Rust run · 2026-12-26

**The generated program ran. The objective did not pass formal verification.** One message in a fresh isolated Studio profile created one objective and one workspace task. Both roles used OpenAI `gpt-6.1-terra`. The worker used minimal execution, workspace write permissions and standard verification. The [original request](../../evals/scenarios/meeting-room.json) changed only the empty subdirectory to `sundial-1226a`. Automatic dispatch was enabled. There was no follow-up message or manual retry.

| Observation | Earlier service · 1220c | Rust candidate · 1226a |
| --- | ---: | ---: |
| Send to terminal workspace state | 822 s | 442.46 s |
| Formal verification | 11/17 then 11/19 | Two blocked submissions |
| Product repairs after review | 2 | 0 |
| Successful tool calls | 52/53 | 32/34 |
| Successful child processes | 6/7 | 8/9 |
| Repeated reads at the same digest and range | 8/32 | 5/10 |
| Workspace model requests | 39 | 31 |
| Tokens including coordination | 1,000,004 | 275,331 |
| Workspace input served from cache | 49.63% | 82.88% |
| Uncached workspace input | 479,050 | 42,557 |

The new run ended 46.2% sooner and used 72.5% fewer tokens, with fewer checks and no repair cycle. These samples do not isolate a runtime speedup. The coordinator used 1,526 tokens in one call. The worker used 248,618 input and 25,187 output tokens, including 206,061 cached input tokens. All 31 worker requests retained the 128,000 output limit. The five-file progress update and the terminal notification required no extra model call.

### What the files demonstrated

- All five supplied tests passed. Separate CLI checks covered capacity ties, adjacent reservations, a leap-day overnight stay, rescheduling rollback, replay after success and business refusal, restart, failed writes and four two-process races. Each race had one winner.
- Inputs larger than SQLite's signed 64-bit range caused a traceback. A sub-microsecond fraction escaped rejection. An invalid integer flag returned the argument parser's plain text despite the documented JSON format. These observations describe the original files. The review did not edit the delivery.
- With seed 1226 the workload made 10,000 attempts, with 9,975 accepted and 25 refused. Three executions of the same frozen inputs measured 440.73, 450.72 and 465.24 attempts/s. The later two occupied 44.44 seconds of process time. The earlier sample measured 10,000 successful bookings under a different workload. Their throughputs are not comparable.

### Why the review stopped

The paid build `f46eecc` used runtime manifest `52ed38c75675`. A tool request exceeded the actual deadline, and an initial test tried to create a temporary database in the read-only snapshot. The worker recovered. Both reviewers then cited inline diagnostics as named tests. Each submitted 14 observations. Strict parsing discarded the individual details and the objective stayed open. There was no formal count of passed items.

An offline replay checked the original plan digests, input manifests, command receipts and source hashes. The corrected verifier preserved all 14 observations and eight original passages in each proposal. It confirmed 6/14 and 5/14 respectively. Both still lacked required CLI launches, and an inline diagnostic could not supply a named assertion. The second proposal also changed a requirement. Exporting and checking each replayed Markdown result preserved the assessment version. This replay granted no credit to the live task. See [the rules](../architecture/verification.md) and [the Windows checks](rust-port.md#live-handoff).

## First delivery and error recovery · 2026-12-20

**The live task scored 11/17 on its first formal review and 11/19 at the end. The objective remained open.** The first independent reviewer submitted 17 passing items. The service failed to recognize how the tests constructed CLI arguments and blocked six items. A read-only replay after the fix produced 17/17 on the first report's coverage check. This did not grant a new formal pass.

Windows build `7c4f72d` ran via `npm run desktop:run`. A new conversation used the [original request](../../evals/scenarios/meeting-room.json) in an empty ZeekTest directory, changing only its name to `sundial-1220c`. Both roles used OpenAI `gpt-6.1-terra`. The workspace used minimal execution, workspace write access and ordinary verification. One workspace confirmation, one message, one objective and one work order. Workspace defaults were restored once the task configuration was frozen. No follow-up prompt or manual retry.

| Metric | 1220a | 1220b | 1220c |
| --- | ---: | ---: | ---: |
| Submission to workspace completion | 10m05s | 9m56s | 13m42s |
| First formal review | 18/19 | 13/16 | 11/17 |
| Final formal review | 20/20 | 18/18 | 11/19 |
| Formal repair phases | 0 | 1 | 2 |
| Successful tool requests | 42/42 | 36/37 | 52/53 |
| Successful child process exits | 8/10 | 9/10 | 6/7 |
| Repeated reads of the same source and range | 0/17 | 0/9 | 8/32 |
| Workspace model requests | 35 | 35 | 39 |
| Tokens including coordination | 862,554 | 694,297 | 1,000,004 |
| Workspace input cache hit rate | 17.26% | 71.14% | 49.63% |
| Uncached workspace input | 686,728 | 191,160 | 479,050 |

### Time and quality

- **Implementation**　Independent review started at 201 seconds, down from 306. All ten initial CLI tests passed, covering non-ASCII years, leap day, capacity limits, same-key retry after refusal and replay after restart. The first draft used ISO parsing. A single sample cannot establish which generated suggestions the model used.
- **Verification**　The first review ended at 329 seconds, leaving about 493 seconds of follow-up, repair and delivery. Implementation input fell from 335,622 tokens to 107,057. Review and repair input combined rose from 293,209 to 792,948. Workspace input was 951,144, including 472,094 cached tokens. Output was 46,961 and coordination added 1,899. Total time and tokens rose by 38.0% and 44.0% respectively. Test breakdown, programs and external load varied across runs.
- **Automatic handling**　The first fault probe left a SQLite connection open and Windows cleanup failed. The reviewer corrected it and ran the probe again. The workspace added a named rollback test for failed writes. All 11 functional tests passed. One read-only tool request included an empty write list and was rejected before the model corrected it. The client displayed progress, follow-up and the final unverified status without a refresh. The session opened with 16 checkpoints.
- **Benchmark**　Both samples completed 10,000 bookings with seed 1220 in 2.423 and 2.872 seconds. The latter measured 3,481.78 bookings/s for application and SQLite transactions only. Closed inputs were identical, but the explicit timeout changed from 600 to 180 seconds and caused an extra measurement. Isolated regression checks now cover reuse within both deadlines and execution when the duration is excessive or unknown.

### Sealed report replay and independent checks

| Original report | Original coverage | Coverage after fix | Remaining issues |
| --- | ---: | ---: | --- |
| First independent review | 11/17 | 17/17 | None |
| Automatic follow-up | 10/17 | 16/17 | First source passage unbound |
| Closing review | 11/19 | 17/19 | Reviewer withheld the fresh build claim and overall source requirement |

Final package `1645b59` replayed original snapshots, successful processes, complete stderr records and original reports. Forwarded positional arguments qualify only with matching native launch records and a protected prefix. Withholding launch proof still gives 11/17 on the first report. File tracing confirmed four direct creations and one edit. A mismatched digest or omitted file invalidated the complete trace. The last two reports retained their reviewers' reservations. No scores were rewritten and no additional model calls were made. See [verification architecture](../architecture/verification.md).

A separate copy passed 11 tests, 1,100 operations and as many retries, 110 daily queries, 50 two-process races and a four-table comparison after replay. Fullwidth, Arabic-Indic and mixed years were rejected. A storage failure left all four tables intact and the same key succeeded exactly once on retry. An additional damaged-log check exposed an uncaught exception for missing fields. The corrected archive adds shape validation and a rollback regression. It passed 12 tests and the independent checks. The original directory retains the live sample without this patch.

## Benchmark reuse and input caching · 2026-12-20

**The first review passed 13/16. One automatic repair brought the second review to 18/18 and the objective closed automatically.** The Windows build at `d72744a` ran via `npm run desktop:run`. A fresh ZeekTest conversation used the [original prompt](../../evals/scenarios/meeting-room.json) with only the empty directory name changed to `sundial-1220b`. Both roles used OpenAI `gpt-6.1-terra`, with minimal workspace execution, workspace write access and ordinary verification. One message, one workspace confirmation and one work order. No follow-up guidance or manual retry. Workspace defaults were restored after the task configuration was frozen.

| Metric | 1219g | 1220a | 1220b |
| --- | ---: | ---: | ---: |
| Submission to workspace completion | 13m43s | 10m05s | 9m56s |
| Successful tool requests | 59/61 | 42/42 | 36/37 |
| Successful child process exits | 11/14 | 8/10 | 9/10 |
| Repeated reads of the same source and range | 6/33 | 0/17 | 0/9 |
| Formal repair phases | 3 | 0 | 1 |
| Workspace model requests | 50 | 35 | 35 |
| Tokens including coordination | 1,410,339 | 862,554 | 694,297 |
| Workspace input cache hit rate | 33.19% | 17.26% | 71.14% |
| Uncached workspace input | 911,851 | 686,728 | 191,160 |
| Final verification | 18/21 | 20/20 | 18/18 |

Compared with 1220a, elapsed time fell by 9.3 seconds, total tokens by 19.5% and uncached input by 72.2%. The workspace used 662,472 input tokens, including 471,312 cache reads, and 29,977 output tokens. Coordination added 1,848. Using unrounded rates, the gain was 53.89 percentage points, about 4.02 from the stage mix and 49.87 from changes within stages. The programs, checks and workloads varied across runs. These numbers describe this sample only.

### Why the previous cache hit rate fell from 33.19% to 17.26%

Rates are weighted by workspace input tokens. Applying the 1219g rates to the 1220a input mix gives 22.74%. In that order of decomposition, the mix accounts for about 10.45 percentage points of the decline. Verification, with about 60% hits, fell from 14 requests to 6 and from 503,424 input tokens to 132,014. Changes within stages account for another 5.49 points, primarily repair falling from 21.91% to 9.69%. Uncached input actually fell from 911,851 to 686,728.

Fourteen implementation requests in 1220a each read just 2,224 cached tokens. A temporary note after tool results shifted the default write boundary to an ending that the next request would replace. Following the [OpenAI caching guide](https://developers.openai.com/api/docs/guides/prompt-caching), the adapter now also marks complete tool batches. Cached prefixes reached 25,502 tokens during implementation and the stage hit rate rose from 10.32% to 80.13%. This comparison cannot identify provider routing or eviction for each miss. Token ratios alone do not measure cost.

### Why the same benchmark ran twice

Of three measurements in 1220a, the second followed a source change. The third had the same closed inputs, command and environment as the second. Reuse used to require a repair phase and equality between two different identities, the isolated view and verification policy. A boolean `remeasure=true` also bypassed reuse. The new path matches each identity to its own prior value, checks the latest receipt and rechecks permission. An additional sample must name the latest process. Read-only lookup in the final build found two input groups in those three records and rejected a change to either identity. [Isolated execution tests](../../tests/runtime/test_sim_measurement_reuse.py) check actual process suppression.

Both 1220b samples used seed 1220 and completed 10,000 bookings, in 2.301 and 2.274 seconds. Source code and the timeout argument changed before the second sample. Redundant executions fell from one to zero. No identical main-task request triggered suppression in this run. Independent review cited the applicable benchmark receipts. The final 4,397.28 bookings/s covers storage transactions under WAL and `synchronous=NORMAL`, excluding CLI startup. The SQLite settings differed from 1220a, so this throughput difference cannot be attributed to the agent.

### Review and desktop checks

- **First review**　The real CLI accepted both Arabic-Indic and ASCII years. Text comparison allowed double booking and missed records in daily queries, affecting three checks. The work order restricted date digits to ASCII and added regression coverage. Review also exercised storage failure and retry. The final item matching the whole prompt cites four paths and two process receipts. The report cites three distinct receipts. All four files match the reviewed snapshot. There was one report reference correction. The follow-up in 1220a did not enter a formal repair phase.
- **Errors and independent checks**　An open SQLite connection prevented cleanup on Windows. The agent fixed it and also corrected a digest after a missing character caused the write to be rejected. A separate copy passed 13 functional tests, 1,100 operations and as many idempotent retries, 110 daily queries, 50 two-process races and a four-table comparison after restart. Replay rebuilt rooms and bookings while retaining request records. Both fullwidth and Arabic-Indic years were rejected. Daily queries for `9999-12-31` are explicitly unsupported. Existing malformed dates require manual remediation.
- **Desktop delivery**　Progress, repair and final messages appeared at about 306, 403 and 596 seconds without refreshing. The link opened the workspace session with 12 checkpoints and 18 final passes. The summary dropped the exclusion of CLI startup. After client fix `12dab62`, a rebuilt client showed that qualification in the original conversation without another model call. The README carried the parallel execution description from the first sample into the second. The latter actually started after functional tests finished. Only that sentence changed in the corrected delivery archive. The original verification files and records remain intact.

## Automatic closure in ordinary mode · 2026-12-20

**Formal verification passed 20/20 and HyperAgent closed the objective.** A new conversation in the Windows production build `4fc3b38` dispatched the [original task](../../evals/scenarios/meeting-room.json) to an empty `sundial-1220a` directory in ZeekTest. Only the directory name changed. Both roles used OpenAI `gpt-6.1-terra` with minimal execution in the workspace, workspace write access and ordinary verification. One workspace confirmation, one message, one objective and one work order. No follow-up prompts, manual retries or previous scores were used. The original workspace defaults were restored after the execution settings were frozen.

| Metric | 1219g | 1220a |
| --- | ---: | ---: |
| Submission to workspace completion | 13m43s | 10m05s |
| Successful tool requests | 59/61 | 42/42 |
| Successful child process exits | 11/14 | 8/10 |
| Repeated reads of the same source and range | 6/33 | 0/17 |
| Formal repair phases | 3 | 0 |
| Workspace model requests | 50 | 35 |
| Tokens including coordination | 1,410,339 | 862,554 |
| Cached workspace input | 33.19% | 17.26% |
| Formal acceptance | 18/21 | 20/20 |

Elapsed time fell by 26.5% and token usage by 38.8%. Cache share declined by 15.93 percentage points. Workspace usage was 860,640 tokens and coordination used 1,914. The two runs produced different programs and check sets. This single pair cannot establish causation. Although the formal repair phase was skipped, one evidence recovery strengthened the rescheduling test and updated the README. A test and an additional probe each encountered Windows cleanup errors from unclosed SQLite connections. Both were corrected automatically. A successful tool request does not guarantee a zero process exit code.

### Evidence behind the verdict

- **First independent review.** 18/19. Passages 1, 2 and 8 had no assigned observations and remained blocked. Dispatch, initial inventory and recorded scope were visible in the initial context. The combined correction form omitted these structured facts, dependency paths and the summary. Post-run fixes retain them in that form and citation-only corrections. Previously empty references remain invalid.
- **Second independent review.** 20/20. The reviewer cited the original assignment as one item. The validated record includes the directory, four files and two execution receipts. The full report has three receipts and one source inspection. This live run completed before the additional closing review was needed. It used a direct citation for the final original rather than the new per-item passage IDs. Offline regressions exercised passage references, rejection of gaps, admission after two reviews and refusal by the final reviewer.
- **Client.** Without refreshing, Studio reported four edited files around second 282 and one outstanding check around second 392. Delivery arrived around second 606. Navigation worked in both directions. The latest of 16 checkpoints showed 20 passes. The original condensed reply omitted the launch command. The fix reserves a short launch line, keeps measurement scope and excludes version digits in code spans from test result detection.
- **Independent audit.** All 13 functional tests, 1,100 operations with as many retries, 110 day queries, 50 independent process races and a four-table restart comparison passed. Fullwidth and Arabic-Indic years were rejected. The last possible date was queryable. No separate edits to the project were needed.
- **Benchmark.** Seed 1220, all 10,000 bookings committed. Runs took 21.301, 21.332 and 21.782 seconds. Source changed before the second. The third reused the same closed inputs but the model explicitly requested `remeasure=true`. The last rate was 459.09 bookings/s, consistent across README, receipt and final message. This measures single-process implementation and SQLite commit time, excluding CLI startup and concurrency. This sample used default SQLite journaling. The previous sample used WAL and `synchronous=NORMAL`. These rates cannot measure ZeekAgent performance.

Run `python -B sundial.py --help` in the project directory for usage. Post-run changes were checked locally with preserved records, with no further paid requests. See the [acceptance rules](../architecture/verification.md).

The final build `a2594ac` passed four package checks, 16 sidecar tests and type checking of 1,639 source files. A read-only replay preserved all 19 observations from the first review and confirmed the four delivered files matched the accepted snapshot. After restarting Studio, the same conversation showed the entry point and the measured result together.

## Shared storage and acceptance evidence · 2026-12-19

**Formal acceptance did not close automatically.** In the Windows production build from `17a6615`, a new HyperAgent session sent the [original task](../../evals/scenarios/meeting-room.json) with only the empty ZeekTest directory changed to `sundial-1219g`. Both roles used OpenAI `gpt-6.1-terra`, with minimal workspace execution, workspace write access and ordinary verification. One workspace confirmation, one message, one objective and one work order. There were no follow-up prompts, manual retries or inherited scores. Workspace settings were restored after dispatch.

| Sample | Elapsed | Tools OK | Rereads | Repair phases | Reported tokens | Cached input | Formally passed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1219f | 11m25s | 68/68 | 11 | 2 | 1,088,157 | 28.36% | 12/20 |
| 1219g | 13m43s | 59/61 | 6 | 3 | 1,410,339 | 33.19% | 18/21 |

Elapsed time includes confirmation and ends at workspace run completion. Usage includes 1,930 coordinator tokens. Cache share uses workspace input only. Six of 33 comparable reads were repeats. The workspace made 50 model requests and 11 of 14 child processes exited successfully. Tool success was 96.72%. Exit codes and formal acceptance are measured separately. Elapsed time increased by about 2m18s and token usage rose by 29.6%. This run had one additional check. A single pair cannot establish an overall improvement in quality.

### Findings and fixes

- **Live updates.** Around second 333 Studio reported four changed files. At second 437 it reported one problem under repair. The first review found one product failure, an unexpected traceback when replaying an unknown event, and five evidence gaps. Automatic repair fixed the error handling. Around second 824 Studio reported that verification remained incomplete. The link opened the workspace session with seven checkpoints. All three updates appeared without refreshing.
- **Command evidence.** The recognizer lost the fixed Python CLI entry when the model used `append` to add options. A separate reproducible race let short-lived processes exit before the monitor started draining output. Read-only replay in the final package used original snapshots, test sources, processes and stderr. Behavioral coverage for the two reviews changed from 10/16 and 12/18 to 15/16 and 17/18. The original product failure and the second review’s missing source coverage remained. Replay checks the verifier and leaves the recorded verdict intact.
- **Three blockers.** The final report lacked a before/after comparison of the edited tests, fresh independent review of destructive event reconstruction and references for the first two source passages. Generic binary media types had prevented access to two text snapshots. Read-only comparison after the fix found the 12 existing tests and one new rollback test. Both ordinary independent reviews had been used. Incomplete reports now retain pending independent review reasons. Empty references supplied by the model remain unresolved.
- **Scope.** One probe started at the root of a projected snapshot containing only `sundial-1219g/meeting.py`. Scope accounting treated this as a live root operation. The final package recovered 11 edits, 14 isolated validations, 19 file reads and one listing. Two failed artifact reads remain separate. Changing the authorized directory, caller or generation denies the corresponding evidence. The [evidence rules](../architecture/verification.md) still apply to every requirement.
- **Delivery audit.** The original passed 13 functional tests, 1,100 operations and as many retries, 110 day queries, a three-table restart comparison and 50 independent two-process races. The last possible date worked. Replacing only the year with fullwidth or Arabic-Indic digits allowed double booking. A separate copy restricts dates and times to ASCII digits. All 14 tests including the regression and all independent checks passed on that copy. The original work order, files and score remain intact.
- **Benchmark.** Three fixed-seed runs completed 10,000 bookings each in 2.158, 2.137 and 2.147 seconds. The last two explicitly requested `remeasure=true`. Code changed before the second. The third used the same command, environment and input digest as the second. Explicit remeasurement was honored. Throughput of roughly 4,634–4,679/s versus 448.90/s previously reflects different generated programs, slot patterns and transaction settings including WAL and `synchronous=NORMAL` in the new implementation. This measures a separate application from the ZeekAgent writer.

### 24 concurrent runs and the shared writer

**The previous 26.6% gap did not reproduce under interleaved measurement.** The historical sessions were about 108 minutes apart with a full regression run in between. Median CPU time rose from 55.70 to 68.80 seconds while median writer acquisitions increased by just 30. Remeasuring unchanged `0d1f828` before any new optimization gave 40.34 seconds, removing about eight seconds of the original 10.15-second gap. There were no contemporaneous frequency or competing process traces. Windows recorded no processor throttling or power transition events in the interval. The remaining historical variation cannot be attributed to a specific process or hardware condition.

| Sample | Seconds per run | Median | CPU seconds | Writer P95 | Claim P95 | Peak working set |
| --- | --- | --- | --- | --- | --- | --- |
| Historical `7f02a05` | 41.50 / 38.11 / 38.21 | 38.21 | 55.70 | 699.81 ms | 1163.84 ms | 381.31 MiB |
| Historical `0d1f828` | 48.36 / 49.15 / 47.46 | 48.36 | 68.80 | 969.40 ms | 1280.35 ms | 397.09 MiB |
| Remeasured `0d1f828` | 40.56 / 40.13 | 40.34 | 57.79 | 732.25 ms | 1101.38 ms | 401.15 MiB |
| Pre-task `17a6615` | 38.75 / 38.67 / 38.36 | 38.67 | 55.73 | 696.74 ms | 1091.91 ms | 405.04 MiB |
| Post-task `2f327a6` | 40.22 / 39.41 / 39.24 | 39.41 | 56.75 | 714.51 ms | 1047.60 ms | 390.04 MiB |

- **Controls.** We interleaved the historical and pre-fix packages with the same interpreter, dependency lock and Electron host. Old/new/new/old took 43.37, 41.75, 41.77 and 43.64 seconds. Only browser asset line endings were aligned. Packages used their original assertions and independent run directories. All 112 work orders passed. The three pre-task rounds passed 84/84 at 24 execution slots, 10 model slots, 142 local requests and 120/200-second deadlines. Both objectives closed independently with one terminal notification each.
- **Diagnosis.** Separate wait and hold timers showed 2,072 checkpoint writes per round. The writer was held for 37.68 seconds in the first instrumented run. Checkpoints took 8.06 seconds and model registration 4.18. Native mutation and commit had distinct worker queue submissions inside the gate. Stream operations looked up owners and runs in separate queries. The first event fetched its database epoch separately. Waiting for each worker handoff held up other writers even when call counts barely changed.
- **Recheck.** The post-fix instrumented run spent 7.40 seconds in checkpoint holds and 36.04 seconds in total holds. SQL statements attributed to writing tasks fell from 24,641 to 22,586. Timed probes are excluded from the table. Compared with the remeasured baseline, pre-task median time fell 4.2% and writer P95 fell 4.8%. Time remained 1.2% above the earliest median. Peak working set increased by 23.73 MiB from the earliest run and the released working set was 339.70 MiB. Short runs cannot rule out long-term leaks.
- **Guarantees.** Writer ordering, separate commits, live lease checks, visibility, generation and rollback all remain mandatory. The database epoch is reused only within its transaction. Regression tests exercise cancellation during an actual SQLite commit and a denied commit.

### Final verification

After the live-task fixes we rebuilt the Windows package and repeated the same workload, deadlines and assertions three times. All 84 additional work orders passed. Against the unchanged same-session control, median elapsed time fell by 2.3%, writer P95 by 2.4% and claim P95 by 4.9%. Elapsed time was 18.5% lower than the slow historical sample and 3.1% above the earliest median. Desktop P95 was 13.34 ms and the released working set was 340.97 MiB. Neither set of short runs timed out or crashed.

Four Windows package checks, 16 sidecar tests, type checks across 1,638 source files, dependency boundary checks and focused regressions passed. The final client and HyperAgent conversation page also opened with a separate empty profile. Post-task fixes were verified with preserved receipts and offline tests. There were no additional paid requests. Automatic closure on a fresh task remains unconfirmed.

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

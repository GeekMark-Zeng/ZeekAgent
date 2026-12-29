---
status: current
reviewed: 2026-12-29
---

# Live comparison · meeting-room reservations

[简体中文](results.zh-CN.md) · [Handbook](../README.md) · [Verification guide](README.md)

**Why did both working programs remain blocked?** In round five, Terra Goal and Sol both passed all 30 external checks. Terra lacked named assertions the reviewer could cite and reached 1/19. Sol lacked accessible assignment evidence and reached 18/19. Both 19/19 verdicts came from subsequent offline replays. The Terra replay used modified tests.

[First four runs](#direct-sessions-on-windows) · [Reruns](#reruns-after-test-recognition-and-provider-fixes) · [Sol dispatch](#sol-dispatch-and-messages) · [Round four](#28-december--fourth-sample) · [Round five](#28-december--fifth-sample) · [Offline replay](#what-the-fixes-prove) · [Reproduce](#check-the-actual-files)

Each direct session starts in a separate empty workspace with the same [request](../../evals/scenarios/booking.json). The deliverable is an offline Node.js CLI with an event log in SQLite, automated tests, a fixed-seed 10,000-request benchmark and a README. The operator submits one message. The controller may perform automatic repairs. The measurements include those repairs.

To compare paths, see [modes and verification strategies](../architecture/execution.md) and the [metrics guide](metrics.md). `30/30` counts external checks. `18/18` or `19/19` counts that run’s formal requirements.

## Direct sessions on Windows

| Model and mode | Active s | Tools OK | Processes OK | Input + output | Cached / input | Last formal result | Independent checks |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| gpt-6.1-terra · Standard | 378.56 | 28/28 | 10/10 | 170,897 + 21,449 | 78.46% | Blocked, 13/18 | 30/30 |
| gpt-6.1-terra · Goal | 372.82 | 24/25 | 9/10 | 143,625 + 22,723 | 78.11% | Blocked, 1/19 | 30/30 |
| gpt-6.1-terra · Sim | 103.74 | 9/10 | 3/3 | 39,572 + 6,836 | 76.55% | Autonomous | 30/30 |
| gpt-6.3-astra · Sim | 117.77 | 10/10 | 5/5 | 54,946 + 6,500 | 81.76% | Autonomous | 30/30 |

[Run metrics](../../evals/runners/metrics.mjs) count recorded tool attempts, including reviewer tools, and provider cache reads divided by input tokens. The initial Terra Standard attempt paused before producing files after 63.86 s, 3/11 successful tool calls and 49,706 tokens. A file-creation request carried a digest for a missing target. The table uses the subsequent independent workspace. The earlier attempt is excluded from its totals.

### Review gaps and failed probes

**What the reviewer missed.** Both formal runs used three reviews. A test file named `test.mjs` was missed. Local helpers could obscure the identity of a second CLI invocation. The runtime now recognizes the source and real relaunches, and signals insufficient distinct cases before review. Replaying the two suites exposed three named tests per suite. Running many operations in one test does not provide a separate observation for every criterion. The stored verdicts are unchanged.

**What failed during execution.** A Goal probe attempted to book an already occupied leap-day interval in the same database. Refusal was correct. One Sim command omitted its input manifest. The runtime now explains how to specify the inputs. Neither event implies a product failure on the independent suite.

## Reruns after test recognition and provider fixes

These are new sessions, not continuations. Each starts with one user message in a new, empty project. There were no steering inputs or manual retries. Tool success counts include negative probes.

| Model and mode | Active s | Tools OK | Processes OK | Input + output | Cached / input | Last formal result | Independent checks |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| gpt-6.1-terra · Standard | 282.29 | 26/26 | 8/8 | 191,429 + 19,320 | 75.81% | Passed, 18/18 | 30/30 |
| gpt-6.1-terra · Goal | 210.86 | 14/15 | 5/6 | 96,682 + 12,359 | 71.26% | Blocked, 18/19 | 30/30 |

Both suites now exposed seven named tests. Standard took 25.4% less active time than its first complete run and used 9.6% more tokens. Its first independent reviewer mistyped the last character of the eighth requirement ID. The second reviewer closed all items. The [review adapter](../../apps/server/src/review/criteria.rs) subsequently gained assignment-local references that restore the complete canonical ID before recording a new response. Unknown IDs still block acceptance.

Goal took 43.4% less time. Its one nonzero exit came from a probe with four fractional digits. The CLI documented and enforced its three-digit precision limit. The first reviewer correctly left the independent combination open. The test compared two computed lists after several mutations without specifying what the surviving records and times should be. The separate CLI checks cannot replace that missing assertion. No product repair was admitted in either recorded rerun.

### Benchmark executions

| Measurement | Initial executions | Rerun executions | Interpretation |
| --- | ---: | ---: | --- |
| Standard | 4 | 2 | Two distinct input manifests. No further benchmark in review. |
| Goal | 3 | 2 | Developer and independent reviewer used the same inputs. Each measured once. |
| Sim, Terra / Astra | 1 / 2 | — | Astra changed its inputs between measurements. |

### Third Goal sample

| Work completed | Observations |
| --- | --- |
| gpt-6.1-terra, new Goal session | 274.12 s active, 15/15 model requests, 19/19 tools and 7/7 processes. No automatic product repair. |
| Usage | 143,696 input and 16,902 output tokens. 112,451 cached input tokens, or 78.26%. The sample took 30.0% more time and used 47.3% more tokens than the previous Goal run. |
| Deliverable | All 30 independent CLI checks passed. The developer started with six named cases and added a seventh for reconstruction. Only one of twelve simultaneous processes acquired the same room and slot. |
| Benchmark | The developer and reviewer each ran 10,000 reservations on the same inputs. They observed 20.351 s and 19.375 s. The second measurement still cost time. |
| Formal result | **18/19, blocked.** The combined scenario now supplied an expected state. Reusing the failure recovery assertion as independent evidence of duplicate ID handling left `entity_identity` unproven. |

**After the sample.** The previous repair path handled a missing combined assertion only. [Two isolated service tests](../../tests/compatibility/runtime/goal-supplement.test.mjs) now exercise the combination and unique-ID cases separately. In each, a local model fixture and real Node.js processes run six tests, append a case in the verified file, run seven tests and submit the new snapshot to a fresh reviewer. Application code stays byte-identical. The new rule covers a single eligible non-browser gap with remaining repair capacity. It gives neither automatic credit nor another attempt after exhaustion. The live result stays at 18/19.

## Sol dispatch and messages

The initial gpt-6.2-sol request was rejected upstream in 1.90 s before dispatch. The response did not establish the exact cause. In the next session both agents used Sol. The coordinator received a single order with a named recipient and the same development request.

| Observed event | Seconds after submission |
| --- | ---: |
| One work item recorded | 13.32 |
| Workspace execution started | 13.34 |
| Environment check reported | 27.75 |
| Request for a decision | 72.97 |
| Workspace result | 82.11 |
| Execution summary and blocked status | 136.07 |

### Scope and duplicate reports in round two

The worker checked the empty workspace and the SQLite module. A policy proposal misread the registered name as a required nested directory and blocked the first file. No deliverable, benchmark or passing review followed. The workspace used 116,153 tokens, with 11/12 successful tools. Dispatch used 2,107 tokens and a review of the blocker used 979. Total use was 119,239 tokens. The three workspace reports were recorded without a separate summarization request.

The issue and result reached the conversation without refresh. Opening the workspace and selecting the sender returned to the exact original request. A duplicate rendering of the result obscured earlier progress. [Scope replay](../../tests/compatibility/coordination/routing.test.mjs) now checks root creation and a genuine same-named subdirectory constraint separately. The client keys progress, decisions and results by event identity. These changes were made after this sample.

Reopening the recorded conversation in the fixed Windows client displayed one progress report, one decision request, one workspace result and one unsuccessful outcome, in that order. Both directions of navigation preserved the exact original user text. This checks the display of recorded events. The historical run remains blocked.

### Third Sol session

The operator submitted the same single order with a new workspace name. The coordinator created one ticket after 13.78 s. The workspace received the instruction about 20 ms later. At 24.06 s the chat showed the checked Node.js and SQLite versions. At 64.86 s it showed the request for a decision. At 74.98 s the user question arrived. The client needed no refresh. Opening the question and selecting the sender returned to the exact original order.

The worker spent 61.16 s active, with 11/11 model calls, 8/9 tool attempts and one successful process. It used 88,349 tokens. Dispatch and blocker evaluation cost 2,155 and 983 tokens respectively. Including both agents, use was 86,564 input and 4,923 output tokens, with 85.83% cache hits. The progress message reused a recorded observation without another model request.

**Still waiting for input.** The write-scope request returned HTTP 200 but its local decision failed. No file, final delivery or benchmark followed. The old record lacks the raw proposal. The exact field that failed cannot be recovered. The [local service replay](../../tests/compatibility/coordination/routing.test.mjs) exercises workspace-only instructions, a narrower path, an omitted field, invalid release IDs and fabricated or incomplete evidence. It checks file admission and holds, not a new live delivery. New standalone checks record the failure category without copying private prompts or model arguments.

## 28 December · fourth sample

The Windows build used service `da5f0c1c2720` and Studio archive `c867394d96de`. Each test used a new project under ZeekTest, workspace write permission and exactly one user input. Both projects started empty. The Sol project received only its local model reference before dispatch. The development prompt was unchanged. Only the destination name in the dispatch envelope changed. Neither run received guidance or a manual retry. The two runs overlapped. The elapsed times describe individual samples, so differences cannot be attributed to code changes alone.

| Measurement | Terra Goal · R3 | Terra Goal · R4 | Sol dispatch · R3 | Sol dispatch · R4 |
| --- | ---: | ---: | ---: | ---: |
| Active workspace time | 274.12 s | 227.45 s | 61.16 s | 78.43 s |
| Workspace model requests OK | 15/15 | 15/15 | 11/11 | 5/6 |
| Tools OK | 19/19 | 19/20 | 8/9 | 4/4 |
| Processes OK | 7/7 | 7/7 | 1/1 | 1/1 |
| Reported tokens, including coordination | 160,598 | 139,495 | 91,487 | 32,923 known |
| Cached input | 78.26% | 74.06% | 85.83% | Unknown |
| Deliverables | 4/4 | 4/4 | 0/4 | 1/4 |
| Independent CLI checks | 30/30 | 30/30 | No CLI | 30/30 |
| Formal outcome | 18/19 blocked | 18/19 blocked | Awaiting input | Recovery required |

### Terra · a missing link to an existing assertion

In `rust-1228-r4-terra-goal`, seven tests passed. One of twelve simultaneous writers acquired the slot. Two 10,000-request measurements on the same inputs took 12.569 s and 12.659 s. The developer and independent verifier each ran the benchmark once. Goal requires an independent check. Neither result includes CLI startup overhead. One edit supplied an incomplete revision. The tool refused it and Terra corrected it. The run consumed 126,008 input and 13,487 output tokens, with 93,320 cached.

The reviewer named the failing dimension, process and file. It described sharing the failure-recovery method but omitted the structured reference. This left the conditional identity check ineligible for a test edit. The new [reference step](../architecture/verification.md#one-missing-named-check-in-goal) asks the same reviewer to identify a verified method or decline. The original judgment stays blocked. This step can add one model request to an eligible future review. It cannot authorize a file write on its own.

**Separate offline result.** A local fixture used digest-checked copies of the four R4 files with the original request and fresh processes. It reproduced 18/19, selected the verified recovery check, added one test for duplicate and cancelled IDs, ran eight tests and obtained **19/19** from a new read-only review. Only the test file changed. No live result was overwritten. Whether Terra makes the same selection unaided remains unverified.

### Sol · successful dispatch, incomplete delivery

In `rust-1228-r4-sol-hyper`, Sol created one work item at +13.54 s. The worker received it 31 ms later. The environment report arrived at +28.09 s without refresh. The worker wrote `booking.mjs` at the project root. Its sixth model request produced no confirmed result in 32.24 s. At +92.02 s the conversation reported the blocker. The session link and the sender both led to the correct record. There was one planning request and no extra inference for reporting.

The CLI passed the independent checks. Tests, benchmark and README were missing. No final delivery or formal verdict was issued. Usage covers 2,129 coordinator tokens and 30,794 worker tokens. The last exchange has no receipt, so its cost and the complete cache rate are unknown. The old record cannot distinguish a transport interruption, an HTTP error or invalid response data. Elapsed time alone cannot prove a timeout.

After the sample, [routing tests](../../tests/compatibility/providers/routing.test.mjs) checked these failure categories with loopback responses. A [restart replay](../../tests/compatibility/coordination/reports.test.mjs) kept one progress update and one linked blocker without forwarding or repeating the uncertain request. This does not establish successful live delivery.

## 28 December · fifth sample

**Both projects passed all 30 external checks. Neither live run closed.** Studio used service `08e15263b63f` and archive `05377dda9f2a`. Each task started in a new ZeekTest directory and a separate session. Each received one unchanged request with no follow-up or manual retry. Sol used the same dispatch prefix with the new destination and a project-local model reference. The two runs overlapped.

| Observation | gpt-6.1-terra · Goal | gpt-6.2-sol · HyperAgent and workspace |
| --- | ---: | ---: |
| Formal result | 1/19, blocked | 18/19, blocked |
| Files delivered · independent checks | 4/4 · 30/30 | 4/4 · 30/30 |
| Active workspace time | 334.50 s | 319.75 s |
| Model requests OK | 17/17 | 1/1 coordinator and 18/18 worker |
| Tools OK · processes OK | 25/25 · 10/10 | 22/22 · 5/5 |
| Input + output | 132,601 + 20,334 | 204,458 + 21,543 |
| Total tokens · cached input | 152,935 · 73.14% | 226,001 · 74.45% |
| Runs of the same 10,000-request benchmark | 3 | 2 |

### Why complete submissions still stalled

**Terra.** In `rust-1228-r5-terra-goal`, the developer printed seven successful labels through a custom runner. A twelve-process race produced one winner. A timer measured 9,946 successful requests and 54 conflicts in 18.761 s. Neither the printed labels nor repeated processes bound named tests to the requirements. Only the inspection of an inapplicable dimension passed. The verifier also received test evidence before documenting its own prediction. Relative to the fourth sample, elapsed time grew 47.1% and tokens grew 9.6%.

**Sol.** In `rust-1228-r5-sol-hyper`, one work item was created after 10.90 s. The coordinator used 1,876 tokens and the worker used 224,125. Stage, file and review updates appeared in the conversation without a refresh or a separate summary request. The 10 registered tests passed, including a synchronized two-process race. The developer measured 10,000 non-overlapping bookings in 19.52 s. The two benchmarks used different distributions. After 330.68 s the coordinator surfaced the blocked result. The workspace verifier had no proof of dispatch count, identity and exclusive scope for the first requirement. The host had attached that information only to initial subdirectory observations. This project used the registered root.

### What the fixes prove

The [Goal readiness test](../../tests/compatibility/runtime/goal-supplement.test.mjs) now catches a custom script that exits successfully without registered assertions. A separate prediction precedes inspection when Goal requires an independently derived combination. It uses one model request in each eligible review. No additional review is granted.

| Windows replay with service `40f19f807e23` | Result |
| --- | --- |
| Terra copy | The original script triggered a readiness reminder before review. The controlled developer registered the cases with `node:test` and added boundary assertions in the test copy. The other three files were unchanged. The first reviewer recorded its own expected result before inspection. All 19 items passed. |
| Sol copy | All four files matched the live outputs byte for byte. The [dispatch receipt](../architecture/verification.md#work-assigned-through-hyperagent) identified the sole assignment, four edits, three validation processes and two report types. A reviewer bound the product assertions to the requested work. All 19 items passed and the objective closed. Each of the four notification types appeared once. |
| Reordered inputs | The reviewer requested the same benchmark with the two file paths reversed. Before the fix the replay started a second process. After it the service returned the original process ID and identical output. Replay time fell from 42.65 s to 23.94 s in this pair. A newer unsuccessful execution prevents reuse. |

The replays used scripted loopback responses and real isolated processes. They tested the host and evidence flow. Neither model has independently performed these corrections on the new build. Both original verdicts stand.

## Check the actual files

1. Run `npm run eval:room -- --direct` to display the prompt. Send it in a fresh, authorized workspace. Do not send follow-ups. Wait for the task to finish or explicitly block.
2. Copy the delivered files to an empty staging directory, verify their digests and place [the independent checker](../../evals/scoring/booking.mjs) there as `audit-room.mjs`. Keep the source workspace unchanged.
3. Build `cargo build --locked -p zeekagent-eval --bin zeekagent-grade` and run `target/debug/zeekagent-grade.exe --check <staging-directory> audit-room.mjs` on Windows. Use an absolute path and the original execution boundary. Inspect failures and untested cases individually.
4. Compare [formal evidence](../architecture/verification.md), software behavior and performance separately. Generated benchmark scripts can implement different conflict rates and transaction patterns.

The first 22 checks include interval boundaries, malformed input, atomic changes, replay and two simultaneous writers on new and existing databases. Seven more exercise parallel rooms, dates, identifiers and invalid changes. A thirtieth check removes a recognized projection from a scratch copy and tests replay from the log. Report it as untested if the projection cannot be identified or cleared.

### Behavior outside the independent score

Ten complete projects and the partial Sol CLI passed all 30 checks. The task did not require `+00:00` support or repopulation of a projection table. These are additional observations.

| Sample | Time zone and replay behavior |
| --- | --- |
| First four projects | All rejected direct updates and deletion of event rows. Only Astra accepted `+00:00` and repopulated the cleared projection. The others accepted UTC `Z` and returned the correct replay list |
| Round four | Only Sol accepted `+00:00`. Neither repopulated the deleted projection |
| Round five | Both required UTC `Z`, returned the replayed list and left the projection table empty |

In the first two Sim samples, Astra took 13.5% longer and used 32.4% more tokens while supporting both additional behaviors. This sample is too small to rank models.

[Runtime comparison](rust-port.md) · [Load checks](stability.md)

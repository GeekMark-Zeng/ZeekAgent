---
status: current
reviewed: 2026-12-27
---

# Live comparison · meeting-room reservations

[简体中文](results.zh-CN.md) · [Handbook](../README.md)

Each direct session starts in a separate empty workspace with the same [request](../../evals/scenarios/booking.json). The deliverable is an offline Node.js CLI with an event log in SQLite, automated tests, a fixed-seed 10,000-request benchmark and a README. The operator submits one message. The controller may perform automatic repairs. The measurements include those repairs.

## Direct sessions on Windows

| Model and mode | Active s | Tools OK | Processes OK | Input + output | Cached / input | Last formal result | Independent checks |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| gpt-6.1-terra · Standard | 378.56 | 28/28 | 10/10 | 170,897 + 21,449 | 78.46% | Blocked, 13/18 | 30/30 |
| gpt-6.1-terra · Goal | 372.82 | 24/25 | 9/10 | 143,625 + 22,723 | 78.12% | Blocked, 1/19 | 30/30 |
| gpt-6.1-terra · Sim | 103.74 | 9/10 | 3/3 | 39,572 + 6,836 | 76.55% | Autonomous | 30/30 |
| gpt-6.3-astra · Sim | 117.77 | 10/10 | 5/5 | 54,946 + 6,500 | 81.76% | Autonomous | 30/30 |

[Run metrics](../../evals/runners/metrics.mjs) count recorded tool attempts, including reviewer tools, and provider cache reads divided by input tokens. The initial Terra Standard attempt paused before producing files after 63.86 s, 3/11 successful tool calls and 49,706 tokens. A file-creation request carried a digest for a missing target. The table uses the subsequent independent workspace. The earlier attempt is excluded from its totals.

**What the reviewer missed.** Both formal runs used three reviews. A test file named `test.mjs` was missed. Local helpers could obscure the identity of a second CLI invocation. The runtime now recognizes the source and real relaunches, and signals insufficient distinct cases before review. Replaying the two suites exposed three named tests per suite. Running many operations in one test does not provide a separate observation for every criterion. The stored verdicts are unchanged.

**What failed during execution.** A Goal probe attempted to book an already occupied leap-day interval in the same database. Refusal was correct. One Sim command omitted its input manifest. The runtime now explains how to specify the inputs. Neither event implies a product failure on the independent suite.

## Check the actual files

1. Run `npm run eval:room -- --direct` to display the prompt. Send it in a fresh, authorized workspace. Do not send follow-ups. Wait for the task to finish or explicitly block.
2. Copy the delivered files to an empty staging directory, verify their digests and place [the independent checker](../../evals/scoring/booking.mjs) there as `audit-room.mjs`. Keep the source workspace unchanged.
3. Build `cargo build --locked -p zeekagent-eval --bin zeekagent-grade` and run `target/debug/zeekagent-grade.exe --check <staging-directory> audit-room.mjs` on Windows. Use an absolute path and the original execution boundary. Inspect failures and untested cases individually.
4. Compare [formal evidence](../architecture/verification.md), software behavior and performance separately. Generated benchmark scripts can implement different conflict rates and transaction patterns.

The first 22 checks include interval boundaries, malformed input, atomic changes, replay and two simultaneous writers on new and existing databases. Seven more exercise parallel rooms, dates, identifiers and invalid changes. A thirtieth check removes a recognized projection from a scratch copy and tests replay from the log. Report it as untested if the projection cannot be identified or cleared.

All four projects rejected direct edits and deletion of event rows in this sample. Only the Astra project accepted an explicit `+00:00` offset and repopulated the stored projection after deletion. The other projects accepted the UTC `Z` form and produced the right replay list. The task did not specify either implementation choice. One sample per mode cannot establish a model ranking.

[Runtime comparison](rust-port.md) · [Load checks](stability.md)

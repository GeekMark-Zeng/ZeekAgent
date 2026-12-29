---
status: current
reviewed: 2026-12-30
---

# Execution evidence, supplements and benchmark reuse

[简体中文](evidence.zh-CN.md) · [Handbook](../README.md) · [Formal review](verification.md)

**Identify the claim before deciding to rerun anything.** Test code describes the intended check, a process receipt records execution and a named assertion identifies the observation. All three must refer to the same inputs.

| Claim | Specific check | Common gap |
| --- | --- | --- |
| CLI behavior survives restart | Write, relaunch the real entry point and check the same request ID | Calling the function twice in one process |
| Work can continue after rejection | Compare state before and after failure, then submit a valid request | Only asserting the error |
| A 10,000-write result is trustworthy | Use fixed inputs, measure elapsed time and verify totals and replay | Timing without outcome assertions |
| Mobile storage recovery works | Corrupt, restore, reopen and check state at the requested viewport | Resizing a desktop screenshot |

## Optional source probes

The [JavaScript analyzer](../../core/verification/native/src/javascript/advice.rs) reads a verified, visible source of at most 128 KiB. It parses syntax without running code. The projected tool result can carry `input_probes` when the current request allows Node validation.

| Structure | What a new check could reveal |
| --- | --- |
| Direct JSON parsing from command-line arguments, plus integer validation | Send `1` and `1.0000000000000001` as original numeric tokens. A round trip through a JavaScript number first would erase the difference. Check the response and stored state. |
| Static SQL with before-update and before-delete triggers on the same SQLite table and no visible before-insert trigger | In a disposable database, check replacement on a separate connection for each unique key. |

A developer sees suggestions on a changed version. An independent reviewer must read the file in its own scope. Only complete, matching bytes can produce a hint. The projection omits a hint when the model window is full. Dynamic SQL, wrappers and custom parsers may escape detection. No source pattern alone establishes a defect, grants execution, starts a test or satisfies an acceptance item.

## From a test name to an observed process

An explicit Node test script can exit successfully with zero recognized assertions. For a task needing multiple named checks, the [command selector](../../core/verification/native/src/command.rs) can point the developer to the changed test file even in this case. The receipt, scope, file version and write access must still match. Register the tests with `node:test` and run `node --test <file>`. Printed labels and process success alone never become assertions.

For Goal tasks, the service recognizes a declared command such as `Command: node orders.mjs <file>`. Ambiguous paths, test runners and measurement helpers cannot substitute for the entry. If the task has data constraints, the readiness pass checks for two distinct named cases with observed CLI launches. Their presence alone says nothing about which boundaries they tested. The reviewer must check the actual cases.

The [Node analyzer](../../core/verification/native/src/javascript/suite/checks.rs) recognizes an inline `promisify(execFile)` and a module-level constant bound to the same wrapper. It checks both built-in imports, the current executable and the resolved entry point. A passing assertion and the child launches observed in that execution are still required. Shadowed bindings, other targets or source alone cannot establish a restart.

A test may destructure a launcher with `const {send} = fixture(t)` or bind a directly returned function with `const send = fixture(t)`. The [helper resolver](../../core/verification/native/src/javascript/suite/checks/helpers.rs) follows immutable bindings and directly returned object literals in their lexical scope. Only reachable calls count. Creating a fixture, dynamic keys, spread overrides and ambiguous return paths cannot prove a launch.

The [Windows observer](../../adapters/sandbox/native/src/windows/launch/node.rs) links each test worker to its direct children within the current job. A process ID can be used again only after an exit and a strictly later OS creation time. Duplicate exits, unfinished children and uncertain ownership invalidate the launch observations. The job's process count alone cannot establish which entry ran.

For a restart, run the **same entry at least twice in one named test**. Use the current executable and an absolute path such as `join(import.meta.dirname, "import.mjs")` so the observer can match it to the registered file. Two tests with one launch each cannot prove reopening. When the plan requires both successful and refused keyed retries, provide two distinct named tests that each relaunch the CLI. The one-time [readiness check](../../core/verification/native/src/readiness.rs) distinguishes these cases before review. The reviewer sees `minimum_launches_in_one_assertion` on applicable criteria. Neither signal awards credit.

For example, a helper calls `node import.mjs` twice in one test. Analysis checks that both calls are reachable. Observation must match two actual child processes. Running a helper alone or printing the command cannot prove restart behavior. See the [live evidence gap](../verification/stock-closure.md).

## One missing named check in Goal

Two behaviors can require different assertions. For example, checking that a rejected duplicate leaves the data intact can establish failure recovery. To establish identity separately, a distinct named test can distinguish duplicate entities from legal repeated references. Rerunning the same method supplies no additional assertion.

The [decision](../../core/verification/native/src/decision.rs) can allow one test addition when the first independent reviewer reports a single blocked, built-in non-browser dimension. A passed item in the same execution must identify exactly one changed, readable test file. Any cited method must match that verified file and process. Conditional dimensions require an explicit matching assertion. Inspection, an unsupported applicability claim, a stale receipt, a product failure or an exhausted repair or review limit cannot authorize this edit.

### Resolve the reference before permitting an edit

Sometimes a reviewer names the process and file but omits the shared assertion. The [reference step](../../apps/server/src/review/gap.rs) lets that reviewer make one read-only selection among already verified dimensions on the same process, test file and inputs. This can cost one additional model request. It offers no execution tools. An unknown selection or `none` preserves the original block. An exact selection links the existing scenario and **still leaves the item blocked**. Only a new test with a separate assertion can supply the missing evidence.

The service rechecks authority and charges the existing repair allowance. The [developer cursor](../../core/runtime/src/shortcuts/mod.rs) binds the path, file digest and coverage key. The host supplies the [canonical requirement](../../core/verification/native/src/requirements.rs) without copying reviewer prose. Earlier checkpoints with only a path and digest still mean an independent combination check. Resuming preserves the original operation key.

The developer can insert lines once while preserving the matched text, then run the affected suite with the test in its input snapshot. File replacement, product edits, shell execution, delegation and extensions remain unavailable. The next read-only reviewer must verify the changed inputs. See the [decision tests](../../core/verification/native/tests/verifier/finalization.rs) and [service replay](../../tests/compatibility/runtime/goal-supplement.test.mjs).

## Expensive measurements

A requested standalone Node benchmark with a verified timing record can also reveal a missing named assertion. The service checks the authorized process, current inputs, source and captured output. When possible, put a named test around the measurement from the start and assert the workload totals and resulting state. The service combines these gaps with any existing readiness reminder. Resuming a checkpoint does not create another opportunity.

Keep a fixed-seed benchmark separate from ordinary tests. Store the seed, work count and numeric result in the program output. When the [measurement selector](../../core/verification/native/src/measurement.rs) can prove the same invocation, input manifest, command, environment and valid execution boundary, an eligible ordinary collection may reuse a measurement. Only a standalone benchmark may match a permutation of the same unique input paths. Each list stays bound to its original request. A containing directory is a different declaration and argument order still matters. A newer failed or unconfirmed execution with the same files supersedes the old measurement in either order. The stored duration must fit the old and new deadlines. Goal review and explicit remeasurement have separate rules.

After a developer requests reference collection, an admitted read-only collector with validation access can see up to three current `recorded_measurement` summaries. These contain elapsed time and [selected numeric fields](../../core/verification/native/src/measurement.rs), without arguments, raw output or assertion keys. A receipt stays marked `receipt_only`. These summaries are not supplied for independent Goal measurements.

A measurement alone cannot replace a behavior assertion. `reused_measurement=true` with `new_process_started=false` points to the original process. Count that process once. Changed files, a new seed, incomplete output or an explicit request for fresh measurement can require a new process.

A standalone Node benchmark can report a one-level breakdown. The following example is one complete line of JSON.

~~~json
{"count":800,"seconds":0.75,"operations":{"create":400,"change":400}}
~~~

Counter names must be nonblank and values must be nonnegative integers. The result still needs at least two top-level numeric fields and a positive timing value traceable to the source. Counters cannot satisfy either condition. The selector still treats `node bench.mjs` and `node --test bench.mjs` as distinct commands.

The selector checks each potential remeasurement instruction separately. In Chinese, a prohibition on reusing an assigned identifier alone does not request another measurement. A prohibition on reusing prior measurements, an ambiguous prohibition, a separate clause requiring another run or an explicit remeasurement parameter still prevents reuse.

[Browser actions and viewports](tools.md#browser-checks) · [Receipt tests](../../core/verification/native/tests/verifier/) · [Live results and replays](../verification/stock-closure.md)

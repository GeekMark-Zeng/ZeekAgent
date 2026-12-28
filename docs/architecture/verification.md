---
status: current
reviewed: 2026-12-29
---

# What counts as verified?

[简体中文](verification.zh-CN.md) · [Handbook](../README.md)

Start with the task’s frozen strategy. A new [Sim task](execution.md) can finish once the agent has answered and the host has reconciled the effects. Its `not_required` status carries no formal verdict. Standard can enter verification. Goal uses Standard with independent review.

| Observation | Meaning |
| --- | --- |
| Execution finished | Read the result and its limitations. Execution ended. |
| Passed | Evidence for this requirement matched the current inputs and authorization. |
| Failed | An observed result contradicted the requirement. |
| Blocked | An observation or authorized prerequisite is missing. |
| Stale | The observation belongs to a different input or review boundary. |

## One requirement, one owner

The [planner](../../core/verification/native/src/requirements.rs) retains the user’s original passages and assigns concrete criteria. A report may reference a unique criterion or an exact passage. A combined task can include an owner and several participants. The service keeps source identity, file digests, permission boundary, generation, actor and review version together.

~~~mermaid
flowchart TD
  A[Original requirement] --> S[Authorized snapshot]
  S --> R{What was requested?}
  R -->|Read or explain| Q[Read the source and quote the exact passage]
  R -->|Execute| T[Observe a named test or a browser assertion]
  Q --> G[Validate source and identity]
  T --> G
  G -->|Supported| P[Pass the individual claim]
  G -->|Product defect| F[Preserve failure and repair if permitted]
  G -->|Missing evidence| M[Collect the missing proof]
  G -->|Inputs changed| N[Bind a new snapshot]
~~~

A read-only assignment with explicit requirements remains subject to its review policy. A verifier must use the files it actually read. The [quote resolver](../../core/verification/native/src/inspection.rs) locates contiguous text and checks an explicit line number where supplied. Conflicting references, stale bytes and manually written line ranges cannot establish provenance.

### Work assigned through HyperAgent

The [dispatch receipt](../../adapters/storage/native/src/hyper/review.rs) belongs to the registered workspace and active session even when every file is at the workspace root. A single delivery row only proves that one item was sent. The service also checks the original input, the full target list and the other assignments before identifying a sole work item. The reviewer receives no sibling workspace names or report text.

The [operation log](../../adapters/storage/native/src/verification/provenance.rs) can link that work to confirmed edits and validations on the same working copy. A report type is shown only when the matching handoff and notification agree. These facts can establish scope. They supply no test assertions, no claim of an empty directory and no credit for a future reply. HyperAgent publishes the outcome after the workspace finishes.

## Commands and browser checks

| Evidence | What is checked |
| --- | --- |
| [Test receipt](../../core/verification/native/src/command.rs) | The declared input set, program, arguments, successful result, output completeness and a named assertion in the matching source. |
| [Node test](../../core/verification/native/src/javascript.rs) | Test registration, assertion reachability and the scope of helpers. A shadowed name or unreachable launch cannot provide restart evidence. |
| [CLI launch](../../core/verification/native/src/requirements/observed.rs) | The expected entry, actual launched program, arguments and authorized working directory. A helper or benchmark cannot silently replace the product entry. |
| [Browser](../../core/verification/native/src/browser.rs) | The paired host, frozen file set, target viewport and observed steps. A touch requirement needs a corresponding touch action. A recovery claim must show the requested post-recovery state. |
| [Changed tests](../../core/verification/native/src/regression.rs) | Replacement checks must retain the behavior the original tests protected. A deletion needs a current replacement or a recorded explanation and review. |

For example, a calendar boundary test and an invalid date test provide two independently named observations. Running the same named test twice still provides one witness. For a persistence claim a relevant test must reopen the real entry. [Keyed retries](../../core/verification/native/src/requirements/retries.rs) require different scenarios for success and refusal. Each must exercise the actual CLI twice where command entry is required.

### Before the first review

For writable Standard and Goal tasks with automatic validation, an explicit request to implement or test data behavior can expose a compact [test outline](../../adapters/storage/native/src/verification/readiness.rs) before the first edit. It uses the [same coverage rules](../../core/verification/native/src/requirements.rs) as the reviewer, distinguishing independent checks from dimensions that apply only to a particular data model. The outline creates no result, file access or model call. The actual snapshot determines browser and persistence requirements. Chat and Sim omit this outline.

The [readiness pass](../../adapters/storage/native/src/verification/readiness.rs) applies only to eligible automatic plans and current writable test paths. It builds a single bounded index of authenticated commands. It can give the developer one combined reminder about a missing failure transition, relaunches and too few distinct checks. It excludes dimensions that may instead be inspected when estimating the minimum number of executable checks. The reviewer still decides whether inspection is valid. A reminder does not pass an item or consume a review.

An explicit Node test script can exit successfully with zero recognized assertions. For a task needing multiple named checks, the [command selector](../../core/verification/native/src/command.rs) can point the developer to the changed test file even in this case. The receipt, scope, file version and write access must still match. Register the tests with `node:test` and run `node --test <file>`. Printed labels and process success alone never become assertions.

For Goal tasks, the service recognizes a declared command such as `Command: node orders.mjs <file>`. Ambiguous paths, test runners and measurement helpers cannot substitute for the entry. If the task has data constraints, the readiness pass checks for two distinct named cases with observed CLI launches. Their presence alone says nothing about which boundaries they tested. The reviewer must check the actual cases.

The [Node analyzer](../../core/verification/native/src/javascript/suite/checks.rs) recognizes an inline `promisify(execFile)` and a module-level constant bound to the same wrapper. It checks both built-in imports, the current executable and the resolved entry point. A passing assertion and the child launches observed in that execution are still required. Shadowed bindings, other targets or source alone cannot establish a restart.

A test may obtain its launcher through `const {send} = fixture(t)`. The [helper resolver](../../core/verification/native/src/javascript/suite/checks/helpers.rs) follows immutable bindings and directly returned object literals in their lexical scope. Only reachable calls count. Creating a fixture, dynamic keys, spread overrides and ambiguous return paths cannot prove a launch.

The [Windows observer](../../adapters/sandbox/native/src/windows/launch/node.rs) links each test worker to its direct children within the current job. A process ID can be used again only after an exit and a strictly later OS creation time. Duplicate exits, unfinished children and uncertain ownership invalidate the launch observations. The job's process count alone cannot establish which entry ran.

A requested standalone Node benchmark with a verified timing record can also reveal a missing named assertion. The service checks the authorized process, current inputs, source and captured output. When possible, put a named test around the measurement from the start and assert the workload totals and resulting state. The service combines these gaps with any existing readiness reminder. Resuming a checkpoint does not create another opportunity.

When a built-in Goal review requires independent composition, the [reviewer](../../apps/server/src/review/composition.rs) makes one preliminary model request per eligible review. It sees only the assigned text and the composition requirement. It records the initial state, interacting operations and expected outcome before it sees any test, receipt or earlier gap. The [journal](../../adapters/storage/native/src/verification/steps.rs) binds that prediction to the inspection and preserves the step order of existing reviews. No inspection is granted for a malformed prediction. A valid prediction earns no credit until the reviewer compares observed behavior and cites a distinct executed assertion. This adds no review slot.

The reviewer receives exact criteria, required dimensions and available [short assertion references](../../core/verification/native/src/references.rs). The same [assessment logic](../../core/verification/native/src/assessment.rs) determines which criteria require two distinct assertions. A compact reference is resolved before the full [report schema](../../contracts/schemas/verification-report.schema.json) and live evidence checks run. Removed files are checked against their [original attribution](../../core/verification/native/src/removals.rs). An observation cannot silently cover a different requirement.

The [review adapter](../../apps/server/src/review/criteria.rs) gives each original requirement a short reference tied to the current assignment and its full ID. It resolves exact matches before the journal records a new response. A copied ID from another review, an altered character or an unknown reference blocks the proposal. The service never fixes an ID by matching similar text. The stored report and older journal entries keep their canonical IDs. Disabling automatic evidence binding also disables this projection.

### Results and repair

A second independent reviewer can receive [evidence gaps](../../adapters/storage/native/src/verification/feedback.rs) from its immediately preceding blocked review. The service checks the admission, parent, generation, input, authority, changes, environment and frozen files. It shares only recognized issue codes, current coverage keys and labels without a binding. The reviewer still has to inspect the current sources and make a complete decision. No response text, private notes or earlier assertion keys are transferred. This projection creates no additional review slot.

| Gap | Next action |
| --- | --- |
| Valid evidence exists but the link is missing | Bind the reference on the same snapshot. |
| A check was never run | Run only the missing check if permitted. |
| A product defect was observed | Preserve the finding and request a repair within policy. |
| Unconfirmed effect, stale input or revoked authority | Stop use of the affected evidence and reconcile it. |
| Review rounds exhausted | Apply the [closing decision](../../core/verification/native/src/decision.rs) and report unresolved items. A missing proof stays open. |

[The review host](../../apps/server/src/review.rs) keys each action to the input snapshot and decision. Restoring a checkpoint cannot replenish the allowed rounds. A confirmed failure takes precedence over an incomplete reference.

### One missing named check in Goal

Two behaviors can require different assertions. For example, checking that a rejected duplicate leaves the data intact can establish failure recovery. To establish identity separately, a distinct named test can distinguish duplicate entities from legal repeated references. Rerunning the same method supplies no additional assertion.

The [decision](../../core/verification/native/src/decision.rs) can allow one test addition when the first independent reviewer reports a single blocked, built-in non-browser dimension. A passed item in the same execution must identify exactly one changed, readable test file. Any cited method must match that verified file and process. Conditional dimensions require an explicit matching assertion. Inspection, an unsupported applicability claim, a stale receipt, a product failure or an exhausted repair or review limit cannot authorize this edit.

Sometimes a reviewer names the process and file but omits the shared assertion. The [reference step](../../apps/server/src/review/gap.rs) lets that reviewer make one read-only selection among already verified dimensions on the same process, test file and inputs. This can cost one additional model request. It offers no execution tools. An unknown selection or `none` preserves the original block. An exact selection links the existing scenario and **still leaves the item blocked**. Only a new test with a separate assertion can supply the missing evidence.

The service rechecks authority and charges the existing repair allowance. The [developer cursor](../../core/runtime/src/shortcuts/mod.rs) binds the path, file digest and coverage key. The host supplies the [canonical requirement](../../core/verification/native/src/requirements.rs) without copying reviewer prose. Earlier checkpoints with only a path and digest still mean an independent combination check. Resuming preserves the original operation key.

The developer can insert lines once while preserving the matched text, then run the affected suite with the test in its input snapshot. File replacement, product edits, shell execution, delegation and extensions remain unavailable. The next read-only reviewer must verify the changed inputs. See the [decision tests](../../core/verification/native/tests/verifier/finalization.rs) and [service replay](../../tests/compatibility/runtime/goal-supplement.test.mjs).

## Expensive measurements

Keep a fixed-seed benchmark separate from ordinary tests. Store the seed, work count and numeric result in the program output. When the [measurement selector](../../core/verification/native/src/measurement.rs) can prove the same invocation, input manifest, command, environment and valid execution boundary, an eligible ordinary collection may reuse a measurement. Only a standalone benchmark may match a permutation of the same unique input paths. Each list stays bound to its original request. A containing directory is a different declaration and argument order still matters. A newer failed or unconfirmed execution with the same files supersedes the old measurement in either order. The stored duration must fit the old and new deadlines. Goal review and explicit remeasurement have separate rules.

A measurement alone cannot replace a behavior assertion. `reused_measurement=true` with `new_process_started=false` points to the original process. Count that process once. Changed files, a new seed, incomplete output or an explicit request for fresh measurement can require a new process.

A standalone Node benchmark can include a one-level breakdown in its single JSON line, for example `{"count":800,"seconds":0.75,"operations":{"create":400,"change":400}}`. Counter names must be nonblank and values must be nonnegative integers. The result still needs at least two top-level numeric fields and a positive timing value traceable to the source. Counters cannot satisfy either condition. The selector still treats `node bench.mjs` and `node --test bench.mjs` as distinct commands.

The selector checks each potential remeasurement instruction separately. In Chinese, a prohibition on reusing an assigned identifier alone does not request another measurement. A prohibition on reusing prior measurements, an ambiguous prohibition, a separate clause requiring another run or an explicit remeasurement parameter still prevents reuse.

## Autonomous testing and progress

Sim can surface [optional input examples](../../core/verification/native/src/advice/) and [feedback from completed runs](../../core/runtime/src/shortcuts/feedback.rs) when the source shape and recorded output support them. The agent chooses how to use these observations. They do not execute code or create an independent review.

[Workspace milestones](../../adapters/storage/native/src/hyper/notices.rs) and [result reports](../../adapters/storage/native/src/hyper/reports.rs) come from execution records. A useful progress update can precede formal acceptance. When comparing modes, report the product checks, the original verdict and the cost of any subsequent work separately.

[Real task results](../verification/results.md) · [Tool access](tools.md) · [Inspect an outcome](../guides/review.md)

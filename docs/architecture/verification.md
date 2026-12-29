---
status: current
reviewed: 2026-12-29
---

# What counts as verified?

[简体中文](verification.zh-CN.md) · [Handbook](../README.md)

**First check whether this task requires formal review.** A new [Sim task](minimal.md) on the self-directed path records `not_required`. Standard checks requirements and observed changes. Goal requires independent judgment. Execution, test results and acceptance answer three different questions.

| Observation | Meaning |
| --- | --- |
| Execution finished | Read the result and its limitations. Execution ended. |
| Passed | Evidence for this requirement matched the current inputs and authorization. |
| Failed | An observed result contradicted the requirement. |
| Blocked | An observation or authorized prerequisite is missing. |
| Stale | The observation belongs to a different input or review boundary. |

## Read the evidence for one example

Suppose the request is “Preserve existing records on duplicate import.” Exit code zero only tells you that a command finished normally. A useful check identifies the revision, input, observed error and whether the original record survived. After an importer edit, check that those observations still apply.

## One requirement, one owner

The [planner](../../core/verification/native/src/requirements.rs) retains the user’s original passages and assigns concrete criteria. A report may reference a unique criterion or an exact passage. A combined task can include an owner and several participants. The service keeps source identity, file digests, permission boundary, generation, actor and review version together.

~~~mermaid
flowchart TD
  A[User request] -->|Inspect| Q[Source and quote]
  A -->|Run| T[Observed assertion]
  Q --> G[Check evidence and owner]
  T --> G
  S[Authorized snapshot] --> G
  G -->|Supported| P[Pass this claim]
  G -->|Defect| F[Repair if allowed]
  G -->|Gap| M[Collect proof]
  G -->|Input changed| N[Recheck snapshot]
~~~

A read-only assignment with explicit requirements remains subject to its review policy. A verifier must use the files it actually read. The [quote resolver](../../core/verification/native/src/inspection.rs) locates contiguous text and checks an explicit line number where supplied. Conflicting references, stale bytes and manually written line ranges cannot establish provenance.

**Who can submit just citations?** The `submit_verification` contract reflects the actor's grant. A developer with write access cannot substitute an `observations` report for execution evidence. A read-only actor inspecting files supplies the assigned `criterion_id`, a finding and exact quotes. A verifier's short identifiers are local to its assignment. Requirements involving execution still need observed assertions.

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

## Before review and during independent assessment

For writable Standard and Goal tasks with automatic validation, an explicit request to implement or test data behavior can expose a compact [test outline](../../adapters/storage/native/src/verification/readiness.rs) before the first edit. It uses the [same coverage rules](../../core/verification/native/src/requirements.rs) as the reviewer, distinguishing independent checks from dimensions that apply only to a particular data model. The outline creates no result, file access or model call. The actual snapshot determines browser and persistence requirements. Chat and Sim omit this outline.

The [readiness pass](../../adapters/storage/native/src/verification/readiness.rs) applies only to eligible automatic plans and current writable test paths. It builds a single bounded index of authenticated commands. It can give the developer one combined reminder about a missing failure transition, relaunches and too few distinct checks. It excludes dimensions that may instead be inspected when estimating the minimum number of executable checks. The reviewer still decides whether inspection is valid. A reminder does not pass an item or consume a review.

The readiness pass and the formal [assessment](../../core/verification/native/src/assessment.rs) now use the same restart predicate. One case must prove reopening the actual program. Keyed retry checks can require two separate cases. These rules apply only on a formal path and do not start a review in Sim.

When a built-in Goal review requires independent composition, the [reviewer](../../apps/server/src/review/composition.rs) makes one preliminary model request per eligible review. It sees only the assigned text and the composition requirement. It records the initial state, interacting operations and expected outcome before it sees any test, receipt or earlier gap. The [journal](../../adapters/storage/native/src/verification/steps.rs) binds that prediction to the inspection and preserves the step order of existing reviews. No inspection is granted for a malformed prediction. A valid prediction earns no credit until the reviewer compares observed behavior and cites a distinct executed assertion. This adds no review slot.

The reviewer receives exact criteria, required dimensions and available [short assertion references](../../core/verification/native/src/references.rs). The same [assessment logic](../../core/verification/native/src/assessment.rs) determines which criteria require two distinct assertions. A compact reference is resolved before the full [report schema](../../contracts/schemas/verification-report.schema.json) and live evidence checks run. Removed files are checked against their [original attribution](../../core/verification/native/src/removals.rs). An observation cannot silently cover a different requirement.

The [review adapter](../../apps/server/src/review/criteria.rs) gives each original requirement a short reference tied to the current assignment and its full ID. It resolves exact matches before the journal records a new response. A copied ID from another review, an altered character or an unknown reference blocks the proposal. The service never fixes an ID by matching similar text. The stored report and older journal entries keep their canonical IDs. Disabling automatic evidence binding also disables this projection.

For launch attribution, a missing independent assertion or measurement reuse, see [execution evidence](evidence.md).

## Results and repair

A second independent reviewer can receive [evidence gaps](../../adapters/storage/native/src/verification/feedback.rs) from its immediately preceding blocked review. The service checks the admission, parent, generation, input, authority, changes, environment and frozen files. It shares only recognized issue codes, current coverage keys and labels without a binding. The reviewer still has to inspect the current sources and make a complete decision. No response text, private notes or earlier assertion keys are transferred. This projection creates no additional review slot.

| Gap | Next action |
| --- | --- |
| Valid evidence exists but the link is missing | Bind the reference on the same snapshot. |
| A check was never run | Run only the missing check if permitted. |
| A product defect was observed | Preserve the finding and request a repair within policy. |
| Unconfirmed effect, stale input or revoked authority | Stop use of the affected evidence and reconcile it. |
| Review rounds exhausted | Apply the [closing decision](../../core/verification/native/src/decision.rs) and report unresolved items. A missing proof stays open. |

[The review host](../../apps/server/src/review.rs) keys each action to the input snapshot and decision. Restoring a checkpoint cannot replenish the allowed rounds. A confirmed failure takes precedence over an incomplete reference.

### What happens after two reviews

Ordinary independent reviews count distinct reviewers for the same scope and policy. After two, missing proof alone does not guarantee another check. Under Standard, a new developer submission may qualify for one final read-only check if automatic isolated review is enabled, evidence is distinct and a required current independent decision or original binding is missing. Goal does not use this exception. Confirmed product failures and unresolved issues remain visible. [Full conditions](../../core/verification/native/src/decision.rs)

### One missing named check in Goal

First look for an existing eligible assertion with a missing reference. If a distinct case is needed, a narrow exception permits one insertion in the specified test file under strict conditions. It grants no product edits. See [conditions and reference handling](evidence.md#one-missing-named-check-in-goal).

## Autonomous testing and progress

Sim can surface [optional input examples](../../core/verification/native/src/advice/) and [feedback from completed runs](../../core/runtime/src/shortcuts/feedback.rs) when the source shape and recorded output support them. The agent chooses how to use these observations. They do not execute code or create an independent review.

[Workspace milestones](../../adapters/storage/native/src/hyper/notices.rs) and [result reports](../../adapters/storage/native/src/hyper/reports.rs) come from execution records. A useful progress update can precede formal acceptance. When comparing modes, report the product checks, the original verdict and the cost of any subsequent work separately.

[Real task results](../verification/results.md) · [Tool access](tools.md) · [Inspect an outcome](../guides/review.md)

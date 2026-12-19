---
status: current
reviewed: 2026-12-19
---

# What counts as verified?

[简体中文](verification.zh-CN.md) · [Handbook](../README.md)

| State | What it establishes |
| --- | --- |
| Execution finished | The run returned. Review the delivery separately. |
| Passed | The required outcome has admissible evidence on the current inputs. |
| Failed | A reproducible observation contradicts the requirement. |
| Blocked | Evidence or an authorized prerequisite is missing. |

### Trace one requirement

1. Keep the original request, assign an owner and identify the concrete outcomes. A multi-part instruction can cite multiple observations. Missing passages remain visible.
2. Bind each claim to its own inspected source or executed assertion. Read-only assignments with explicit checks still need evidence. Behavioral checks require actual execution.
3. For a CLI restart, relaunch the real entry in the named test. For unqualified keyed idempotency, distinguish successful replay, business refusal and transient storage failure. Two citations to the same assertion count once.
4. Reuse a receipt only when its inputs, ownership, scope, environment and capture policy still match. Run missing checks after edits. Keep independent review where mandated.
5. Report what passed, what remains uncertain and where the user can inspect the result.

[CLI evidence](../../core/verification/cli_transaction_evidence.py) connects test code and passing output to the requested entry and the matching read-only snapshot. After a fixed prefix, a command builder can iterate over `**options` with a single list extension per iteration. Rebinding or exposing the argument list, changing the entry, returning early or lacking a passing record disqualifies this proof.

### Expensive measurements

Keep benchmarks separately runnable. For recognized unit tests in minimal mode, `test_sets.quick` omits measurement and `test_sets.benchmark` selects it. During automatic repair an identical isolated Python unittest measurement can return its existing successful receipt. Check `reused_measurement` and `new_process_started`. Request `remeasure=true` for a fresh sample. Mixed runs, changed input, failed receipts and independent review retain their own execution paths.

### Starting directories and operation scope

The [initial inventory](../../adapters/engines/langgraph/verification/verification_delta.py) distinguishes `empty_captured_subtrees` (existing directories with no captured children) from `absent_from_capture` (no entry or descendants captured). Disclosure requires a matching subtree grant and the same capture policy. Resume derives observations from the original snapshot. Missing entries cannot establish physical absence or authorship.

[Operation counts](../../adapters/storage/internal/application/verification_history.py) allow a single write to create its own ancestor directories. A receipt for the target file remains mandatory. Root-level shells, unknown effects, foreign copies and out-of-scope inputs prevent complete scope counts. Counts cannot replace executed evidence or independent review.

### Progress in chat

[Milestones](../../adapters/storage/internal/persistence/hyperagent/milestones.py) use persisted phase changes. The service checks the active assignment and emits a count for the first qualifying check, investigation or repair per generation. Notifications never supply a passing verdict. Explicit workspace reports and evidence-backed delivery remain separate.

[Measured example](../verification/results.md) · [Acceptance code](../../core/verification/outcome_coverage.py)

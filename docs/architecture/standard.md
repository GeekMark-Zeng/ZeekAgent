---
status: current
reviewed: 2026-12-30
---

# Standard execution and Goal review

[简体中文](standard.zh-CN.md) · [Handbook](../README.md) · [Compare modes](execution.md)

**Standard separates implementation, authority and acceptance.** The model chooses how to investigate. The service controls which actions can run. Verification checks the current revision against the original request. A simple question can receive a direct answer. A larger change can be split among developers when the task and permissions warrant it.

## One request, two paths

> Reject duplicate external IDs in the import API. Preserve existing records. Resubmitting the batch after a restart must give the same result. Add automated tests.

| Stage | Ordinary Standard | With Goal enabled |
| --- | --- | --- |
| Admission | Retain the original text and associate requirements with this task | Use the same development tools and bind the `goal` strategy |
| Development | Read the importer and storage code, then decide whether to delegate | The developer still chooses the approach. Eligible tasks can receive coverage guidance before editing |
| Local tests | Run with separate temporary data and record commands, inputs and assertions | Evidence still needs to match this revision. Repeating a call adds no distinct assertions |
| Decision | A valid developer submission can suffice when independent judgment is optional | Independent judgment is required. For composition checks the reviewer derives an expectation before seeing the implementation and tests |
| Gaps | Distinguish missing references, missing execution, harness problems and product defects | Same distinctions. A qualifying single missing test may get a restricted supplement followed by independent review |

A duplicate-ID error proves rejection. Compare state before and after to establish preservation. Restart the real entry point and inspect persistent state to establish behavior after restart. Running one assertion three times cannot demonstrate all three observations.

## The main agent, child developers and reviewers

~~~mermaid
flowchart TD
  M[Main agent] -->|Direct work| W[Workspace tools]
  M -->|Bounded assignment| C[Child developer]
  C --> D[Isolated candidate directory]
  D -->|Results and limits| M
  W --> V[Freeze current inputs and recorded results]
  M --> V
  V --> E{Enough evidence}
  E -->|Independent judgment required| R[Read-only reviewer]
  R --> E
  E -->|Repair allowed| M
  E -->|Pass or preserve gap| F[Deliver outcome]
~~~

| Role | Input and visibility | Permitted effects |
| --- | --- | --- |
| Main agent | Original task, authorized history, instructions, tool results and applicable memory | Use authorized tools, manage the working view and delegate when appropriate |
| Child developer | Assignment, follow-up messages, granted paths, materials and template | Work on bounded candidate files. No recursive delegation, parent context management or unilateral scope expansion |
| Independent reviewer | Assigned requirements, frozen readable files, permitted receipts and known gaps | Perform authorized read-only checks and submit a judgment. Cannot edit product files or inherit the developer's verdict |

These roles have separate invocation identities and inputs even when they share a model. Independence depends on the execution record, read-only boundary and evidence ownership. For assignments across projects, see [HyperAgent](coordination.md).

### Delegation in practice

1. The parent calls `start_agent_task` with purpose, assignment, acceptance criteria and paths. An explicit empty `read_paths` excludes project files. An explicit read list must cover writable files. Parent authority and file ownership still apply.

   With dynamic discovery, ordinary tasks initially offer only the creation tool for delegation. If this parent has unsettled work, the next request includes the authorized query, wait, reply, messaging and cancellation tools. Resumption selects them from live task state.
2. The service checks dependencies and authorization and schedules available capacity. A child works in an isolated candidate directory. It can call `report_agent_blocked` to flag a missing fact.
3. The parent polls with `get_agent_tasks` or waits from a known cursor with `wait_agent_tasks`. Answers, additional messages and cancellation have separate operations. Text alone cannot change file authority.
4. The receiver checks ownership and inputs. For module deliveries, publishing, acceptance and repair have separate records. A child's summary describes its work. The overall verdict still depends on the original requirements.

[Task arguments](../../core/tools/src/tasks.rs) · [Delegation rules](../../core/delegation/native/src/contract.rs) · [Child input](../../apps/server/src/tasks/children.rs) · [Candidates and publication](../../adapters/storage/native/src/delegations/)

## How context changes during the task

In the import example, the main agent, a child and a reviewer each receive input for their role. To read a trace, identify the caller, then check which revision each observation describes.

| Point in the task | What changes in the input |
| --- | --- |
| The main agent reads the interface and store | The user request remains. Two reads issued in one batch enter the next exchange together. If either fails, the agent cannot release that group |
| Keep the interface contract in view | The main agent can inspect editable groups with `manage_context` and pin the contract’s group. This also retains the other output in that batch |
| Delegate test work | The tester receives its assignment and authorized materials. Pinning a parent observation grants no child access |
| Validate again after editing | Earlier reads explain an earlier decision. Inspect the changed revision using current reads and test results |
| Begin independent review | The host assembles separate frozen inputs and evidence. A search summary, an old test or a statement of success cannot replace the required assertion |

For a local question the main agent can work alone. Delegation adds requests and coordination overhead when used. Separate main, child and review usage when comparing runs.

The [driver](../../apps/server/src/tasks/children.rs) checks the durable queue on entry. Creating or resuming a child wakes the corresponding idle parent. Queued work blocked by dependencies or capacity continues to listen for commits. Each claim checks the lease, permission revision and candidate inputs again.

[Working view](context.md) · [Input sources](model-input.md) · [Time and usage](../verification/metrics.md)

After an edit, a [source probe](evidence.md#optional-source-probes) may suggest a concrete example. An independent reviewer can only receive suggestions from its own reads. Formal credit still requires a verified observation.

## What triggers review

- **Direct answer**. Without a formal obligation or an action requiring checks, the model can answer a question such as how an existing function works.
- **Verification**. Goal, registered criteria, applicable managed work and explicit evidence requests can trigger it at admission. Edits, commands, validation, browser observations or a submitted report can also trigger checks. A failed command can still leave real changes.
- **Independent judgment**. Goal, an explicit independence requirement or a high-risk change requires it. Examples include modifying existing tests and removing existing files. Some manual project configurations may skip unselected project checks while preserving protected requirements.
- **Bounded repair**. Automatic repair depends on project settings, write access, current inputs and remaining attempts. A fresh service defaults to at most three automatic repairs, charged to the development. Review attempts are tracked separately. Missing evidence stays visible when attempts run out.

[Entry points](../../apps/server/src/runtime/journal.rs) · [Risk detection](../../core/verification/native/src/regression.rs) · [Policy](../../core/verification/native/src/contract.rs) · [Repair settings](../../adapters/storage/native/src/verification/effective.rs) · [Decision rules](../../core/verification/native/src/decision.rs)

## Where to look after a delivery

Read the answer and turn-specific changes in the conversation. Inspect which tests ran in the execution trace. Then open the checkpoint for the matching revision and inspect its acceptance items. If “retry after restart” is missing, first check the entry point, two observed launches and their association with a named assertion.

[Prompts and tools](model-input.md) · [Main agent context](context.md) · [Review rules](verification.md) · [Supplement regression](../../tests/compatibility/runtime/goal-supplement.test.mjs)

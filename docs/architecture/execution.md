---
status: current
reviewed: 2026-12-29
---

# How Standard, Goal and Sim run a task

[简体中文](execution.zh-CN.md) · [Handbook](../README.md)

Consider “Fix duplicate imports, add tests and tell me the result.” **Standard** can divide the work and verify it according to the task. **Goal** adds an independent review requirement. **Sim** gives one workspace agent control over testing, repair and delivery. The host checks permissions, isolation and recovery in all three cases.

## Choosing a path

| Decision | [Standard](standard.md) | [Standard + Goal](verification.md) | [Sim](minimal.md) |
| --- | --- | --- | --- |
| Good fit | Routine changes or work that benefits from delegation | Multiple requirements needing independent confirmation | One agent investigating and implementing a change |
| Execution policy `harness_mode` | `standard` | `standard` | `sim`, v3 for new tasks |
| Review strategy `verification_strategy` | `standard` | `goal` | `standard`, with separate eligibility for self-directed delivery |
| Development subtasks | When authorized | As in Standard | Unavailable |
| Initial tools | Named file, search, validation and context tools | As in Standard | Typically an authorized subset of `read`, `write`, `edit`, `run`, `search_tools` |
| Managing context | Usually offers `manage_context` immediately | Same, with a separate review input | Discover and load `manage_context` on demand |
| Independent review | Depends on the request, risk and evidence | Required for a pass | Absent on the self-directed path |
| Reading the outcome | Check whether review was required and its verdict | Check outstanding requirements and supporting observations | Compare the answer, changes and receipts. `not_required` means formal review was waived |

**HyperAgent operates upstream.** It can converse, clarify, follow up or dispatch work. This table describes the receiving workspace. One objective can involve several workspaces, each with a single Sim developer. New work with dependencies or joint evidence uses Standard. See [dispatch and handoffs](coordination.md).

## One runtime and two delivery paths

~~~mermaid
flowchart TD
  M[Model request] -->|Action| T[Check access and run]
  T -->|Result| M
  T <-->|Decision| W[Answer or approval]
  M -->|Candidate| F{Review needed}
  F -->|Yes| R[Check evidence]
  R -->|Repair| M
  R -->|Verdict| Z[Settle pending effects]
  F -->|No| Z
  Z -->|Ready| G[Save reply and status]
  Z -->|Unknown| H[Wait for reconciliation]
~~~

The [runtime cursor](../../core/runtime/src/state.rs) records the next step. The [service host](../../apps/server/src/runtime/mod.rs) performs external operations. These states describe a running invocation. The sidebar reports the overall task status.

| Cursor step | What happens | What moves it forward |
| --- | --- | --- |
| `Model` | Assemble a request from authorized sources | Calls lead to `Tools`. A response without calls becomes a candidate answer |
| `Tools` | Match call signatures in order and record each receipt | Return to `Model` once the batch settles |
| `AwaitAnswer` | Keep the outstanding `ask_user` question | Resume after matching input arrives |
| `Review` | Check evidence and arrange independent review if needed | Supplement, repair or record a verdict. Entering this step alone proves nothing |
| `Complete` | Attempt delivery | The host rechecks actual changes, pending actions and new input. It can still return to execution or review |

A nonzero exit normally gives the agent a failure it can investigate. Three or more consecutive failures with the same tool, arguments and failure signature pause execution at a settled batch boundary. For validation commands with an input manifest, [failure detection](../../apps/server/src/runtime/tools.rs) ignores per-attempt process and operation IDs and elapsed time. It still distinguishes manifest, output, exit status, permission revision and generation. The original receipts remain intact. A background command must exit and finish recording changes. After a disconnect, [check the recorded position](../guides/review.md) before repeating a write.

## Which selection takes effect

1. **New work** takes its mode from the draft, workspace, user settings or Standard default, in that order. Goal selects the Standard catalog before admission freezes the configuration. If Sim is disabled, an explicit Sim draft returns `sim_unavailable`. An inherited Sim default falls back to Standard.
2. **Follow-ups** use the saved development policy. Default changes affect later selections. For Goal after Sim, start a new Standard task. Eligible Standard work accepts versioned Goal commands at safe boundaries.
3. **Resume and replay** check identity, generation and permissions. A checkpoint cannot enable new capabilities. Earlier v1 and v2 Sim runs retain their original delivery rules. Check the version when reading older records.

[Admission](../../adapters/storage/native/src/conversations/admission.rs) · [Continuing work](../../adapters/storage/native/src/conversations/development.rs) · [Policy revisions](../../adapters/storage/native/src/verification/policy.rs) · [Delivery boundaries](../../apps/server/src/runtime/journal.rs)

## Follow a specific question

- For what the model receives, read [prompts and tool discovery](model-input.md) and [context selection](context.md).
- For a blocked write, check [scope and permissions](tools.md). Mode and write access are separate decisions.
- If tests pass but the task remains open, compare [formal review](verification.md) with the [inventory trial](../verification/stock-closure.md).

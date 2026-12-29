---
status: current
reviewed: 2026-12-29
---

# How HyperAgent dispatches work and receives results

[简体中文](coordination.zh-CN.md) · [Handbook](../README.md) · [Compare modes](execution.md)

**A conversation holds messages. An objective records one assignment. A work item sends a portion to a workspace.** A conversation can start with discussion and later contain several independent objectives. Each objective tracks its original inputs, requirements, participants, dependencies and outcome. Ordinary conversation can proceed without an objective.

~~~mermaid
flowchart TD
  I{User intent} -->|Chat or unclear| Q[Reply or clarify]
  I -->|Separate| N[New objective]
  I -->|Follow-up| F[Selected objective]
  N --> P[Owners and dependencies]
  F --> P
  P --> A[API item]
  P --> B[Web item]
  A -->|File handoff| B
  A --> S[Results and gaps]
  B --> S
~~~

## Trace a cross-project assignment

Suppose API must deliver an interface description and Web must integrate and test it.

| User message | Expected action | Where to check |
| --- | --- | --- |
| “Compare two approaches first. Hold off on changes.” | Discuss without authorizing writes | A reply with no new work item |
| “Have API produce an interface description and Web update the page using that file.” | Identify participants, artifact and dependency. Start when configuration and authority allow | Owners, handoff and workspace sessions under the objective |
| “Follow up on this task and cover an empty result.” | Append to the selected objective when clear, even after it finished | A new instruction and input revision on the same objective |
| “Continue.” | Clarify when the referent is uncertain | A question without creating work |
| “Start a separate read-only check of the release notes.” | Start a distinct objective using new-task settings | Check its permissions and review strategy. The earlier objective stays unchanged |

[Routing](../../core/coordination/native/src/conversation.rs) validates the source quote and destination. When no objective is selected but the model targets the current one, the service can correct it to a new assignment only for an explicit single order with one matching recipient, no conflict and no dependency. Rejections record a reason category. The service cannot invent a recipient.

## What the coordinator sees

The coordinator and the workspace main agent build separate [working inputs](context.md). The limits below describe current coordination conversation and planning. Workspace model capacity is separate.

| Source | Request content | Boundary |
| --- | --- | --- |
| Current message | Original text, valid reply reference, addressed registered workspaces and applicable handoffs | Matches may include names, paths and aliases. Check what can reach the provider |
| Selected objective | Eligible objective data and recent instructions | Up to 8 earlier instructions within the current boundary, up to 2,048 characters each |
| Recent chat | Completed replies or clarifications for the same conversation and objective selection | Up to 12 turns, compacted to 2,000 characters for user input and 3,000 for the answer |
| Eligible preferences | Reference material for decisions | Cannot authorize work |

[Chat history](../../adapters/storage/native/src/hyper/conversations.rs) and [objective instructions](../../adapters/storage/native/src/hyper/context.rs) must also match database and context epochs, model and binding fingerprint. Sharing a workspace does not merge conversation histories. Authorized [coordination preferences](memory.md) or shared project files can appear in several conversations. [Request assembly](../../adapters/storage/native/src/hyper/jobs.rs) builds separate inputs for handoff decisions, synthesis and review.

## From plan to execution

1. [Materializing the plan](../../adapters/storage/native/src/hyper/planning.rs) checks ownership of substantive requirements. Joint requirements retain an owner and participants. Missing workspace, ownership or authority needs resolution.
2. [Dispatch](../../adapters/storage/native/src/hyper/dispatch.rs) checks the registered root, location revision, model and effective access. A workspace name addresses a recipient. Only an explicit subdirectory instruction restricts delivery to that subpath. With automatic dispatch off, the plan alone cannot show execution.
3. Independent items can run concurrently when capacity permits. New items with dependencies or joint proof use Standard. A handoff exposes designated immutable material. The recipient pages through `list_handoffs` and `read_handoff` without gaining access to the producer's entire directory.
4. [Delivery](../../adapters/storage/native/src/hyper/delivery.rs) binds the current item, run generation, source and eligible answer. Formal success requires the matching verified document. Eligible self-directed Sim work can deliver a `not_required` answer, recorded as not applicable in the summary.

## Progress and formal closure

| Message | What it establishes |
| --- | --- |
| Milestone | [Service milestones](../../adapters/storage/native/src/hyper/notices.rs) use recorded state and deduplicate by item, run, generation and stage. Display requires no separate model call |
| Workspace report | `report_to_coordinator` carries progress, results or a request for a decision. [Report records](../../adapters/storage/native/src/hyper/reports.rs) retain provenance |
| Execution ended | Open the matching workspace for its answer. Check execution, cancellation and verification separately |
| Objective outcome | An ordinary summary can identify finished and unfinished work. Synthesis, handoffs or formal checks may still require dedicated model requests and evidence |

In the [inventory trial](../verification/stock-closure.md), Sol dispatched one item and delivered all four files. One formal requirement was still missing. The conversation reported the evidence gap. Trace the workspace link to compare tests, revisions and review items for that exact assignment.

[Using the workspace UI](../guides/hyperagent.md) · [Routing tests](../../tests/compatibility/coordination/routing.test.mjs) · [Handoff tests](../../tests/compatibility/coordination/handoffs.test.mjs) · [Context tests](../../tests/compatibility/coordination/context.test.mjs)

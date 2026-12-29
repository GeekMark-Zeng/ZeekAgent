---
status: current
reviewed: 2026-12-29
---

# How context enters the next model request

[简体中文](context.zh-CN.md) · [Handbook](../README.md) · [Compare modes](execution.md)

Studio can show a full conversation while the main agent receives a newly assembled input on every call. **History records what happened. A working view selects what to reference. A request adds instructions and tools.** A long log can still be in the conversation when the model needs to inspect part of it again.

[Standard](standard.md) and [Sim](minimal.md) share this mechanism. They differ in initial instructions, space occupied by tool definitions, discovery of context controls and whether review gets its own input. This page covers the main workspace agent. Children, reviewers and [HyperAgent](coordination.md) build separate inputs.

[Grouping](#four-steps-per-request) · [Agent control](#which-groups-the-agent-can-manage) · [Capacity](#when-input-exceeds-capacity) · [Usage](#why-three-numbers-can-differ) · [Long-term memory](memory.md)

## Four steps per request

~~~mermaid
flowchart TD
  A[Authorized history] --> B[Group by source]
  S[Selected summaries] --> B
  B --> C[Apply view edits]
  D[Model window] --> E[Compute capacity]
  F[Reserve and overhead] --> E
  C --> G[Fit whole groups]
  E --> G
  G -->|Fits| H[Check sources and send]
  G -->|Required input too large| I[Pause and preserve]
~~~

1. **Select sources.** The [storage adapter](../../adapters/storage/native/src/inference/context.rs) selects visible versions by session, context epoch and active actor. Forks inherit allowed frozen versions. Earlier ordinary assistant replies retain text without executing historical calls. User additions wait for related tool calls to settle before entering the correct position.
2. **Form groups.** A user message, an earlier reply or one tool exchange with all its results is a group. Two reads from one answer need both matching results. Missing, duplicate or misattributed calls cannot form a complete input.
3. **Choose the view.** The service reconstructs the groups, applies this actor's choices and fits them into the physical window. Identity, permissions and sources are checked again. Removing a result from the view preserves durable history and acceptance evidence.
4. **Build the request.** The [builder](../../core/runtime/src/input.rs) combines role, authorized tools, task notes and retained groups. A [pre-send record](../../adapters/storage/native/src/context/capture.rs) binds sources, instructions, memories and model. A quoted observation cannot authorize new work.

## Which groups the agent can manage

| Eligible for selection | Protected or indivisible |
| --- | --- |
| Assistant replies from earlier turns | User text, system and runtime instructions, applied history summaries |
| Settled, re-readable file, directory, search, Git query and artifact results | Writes, workspace commands, unfinished exchanges and the control tool's own receipts |
| Eligible validation, browser, process query or discovery results | A failed result or an ineligible call protects the entire batch |

See [`View::manage`](../../core/context/native/src/lib.rs) and the [storage eligibility list](../../adapters/storage/native/src/inference/context.rs). Standard normally offers `manage_context` immediately. Sim normally loads it via `search_tools`. Disabling `working_context` or withholding tool access removes this option.

### Example — keep an interface description and shorten search results

The following tool arguments use illustrative IDs. Each `manage_context` call must run alone.

~~~json
{"action":"inspect"}
~~~

`inspect` returns up to 24 editable groups, newest first, with categories, tool names, estimated sizes, states, IDs and the current revision. It omits the private content. Page via `next_offset`. Suppose group A describes the interface and group B pairs a search and file read.

~~~json
{"action":"pin","revision":"ctx_rev1","groups":["g_A"]}
~~~

~~~json
{"action":"summarize","revision":"ctx_rev2","groups":["g_B"],"summary":"The importer calls saveBatch. Check for duplicate IDs before persisting."}
~~~

~~~json
{"action":"restore","revision":"ctx_rev3","groups":["g_B"]}
~~~

- `pin` protects the original. Use `unpin` before summarizing or releasing it.
- `summarize` takes up to 1,200 characters from the caller and records `evidence: false`. `archive` or `release` omits the whole group.
- `restore` or `recall` reopens the original without rerunning the command. Automatic selection also protects restored groups. The contents still reflect the earlier observation. Read again for current state.
- An edit checks 1–16 distinct groups before applying any change. Supply the latest returned revision. Inspect again if a new observation, a permission change or an edit invalidates it. Group IDs cannot be borrowed across sessions.

## When input exceeds capacity

The [model profile](../../core/models/src/profile.rs) distinguishes shared and input-only windows. A shared window reserves the maximum output. An independent input window uses the full input capacity. Subtract estimated fixed prompts, required reminders and tool schemas before fitting message groups.

**Example.** A shared window of 32,000 with 4,000 reserved for output and 3,000 for fixed content leaves about 25,000. If groups total 28,000 and the oldest eligible group costs 4,000, omitting it retains 24,000. This estimate is calculated before sending. The provider receipt determines actual usage.

When [automatic selection](../../core/context/native/src/project.rs) is enabled, the host omits the earliest editable groups only if over capacity. It protects pinned and restored groups and the final group. When disabled, it skips this automatic pass. If fixed or required content still exceeds capacity, the run pauses. This pass preserves history and makes no separate summary request.

### Four operations with different effects

| Operation | Decision maker | Separate summary request | Effect |
| --- | --- | --- | --- |
| Automatic window fitting | Service | No | Omit old eligible groups for this request. Reconsider on the next one |
| `manage_context` | Current agent | No. The tool exchange and next turn still consume ordinary tokens | Persist the actor's choices with the cursor |
| Manual compression | User previews and applies | Preview calls the summary model, possibly in segments | Apply a compatible summary and retain quoted user requests |
| Clear effective context | User | No | Advance the session's context epoch. Preserve history, checkpoints, files and separate memory |

[Manual compression](../../adapters/storage/native/src/context/manual.rs) retains the latest user input and ineligible fragments. Apply checks the preview, expiry, sources, model and revision again. Workspace settings alone cannot redirect a private transcript to another summary provider. Sessions containing shared handoff history cannot send it to a summary model. Reused [historical summaries](../../adapters/storage/native/src/context/summaries.rs) require complete ordered sources without overlap. Manual selections take precedence.

## Why three numbers can differ

| Where to look | What it measures |
| --- | --- |
| Studio context window | The [estimate](../../adapters/storage/native/src/context/window.rs) includes conversation, system and tools. The compression recommendation deducts an error margin and recent growth. It may appear before actual overflow |
| One outgoing request | Selected groups, current rules, tools, attachments and feedback. Estimates guide selection. The provider adapter performs final encoding |
| Total task usage | Sum over many calls, potentially including the same prefix several times. Cached reads are usually included in input and should not be added again |

With resource feedback enabled, the runtime can attach a usage note every eighth cycle when the last message is a tool result and more than 512 estimated tokens remain. At 72% utilization or higher, every third cycle is also eligible. The note still has to fit and lasts for one request. It does not itself compact context, stop work or send a user-facing progress message.

[Run usage and caching](../verification/metrics.md) · [View tests](../../core/context/native/tests/views.rs) · [User controls](../guides/context.md) · [Prompts and prefix caching](model-input.md) · [Review and evidence](verification.md)

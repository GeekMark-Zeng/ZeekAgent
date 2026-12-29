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
3. **Choose the view.** The service rechecks actor, permission, context epoch and message order, reuses a valid prefix and groups new messages. It applies this actor's choices and fits them into the model window. Archiving affects only the outbound view.
4. **Build the request.** The [builder](../../core/runtime/src/input.rs) combines role, authorized tools, task notes and retained groups. A [pre-send record](../../adapters/storage/native/src/context/capture.rs) binds sources, instructions, memories and model. A quoted observation cannot authorize new work.

### Five tool calls in one answer

~~~mermaid
sequenceDiagram
  participant M as Model
  participant R as Runtime
  participant J as Journal
  M->>R: Request five reads in one answer
  R->>J: Record the answer, version and call order
  loop Each read
    R->>J: Check current access, proposal identity and signature
    J-->>R: Confirm eligibility
    R->>J: Execute and persist this result
  end
  R->>J: Recheck visible sources and the saved prefix
  R->>M: Append one group with all five results
~~~

Ordinary calls consume the committed batch without parsing the conversation for every action. Context edits, steering and recovery reconstruct the necessary state from durable records. Before the next request, the [reuse check](../../adapters/storage/native/src/inference/context/reuse.rs) reads eligible rows in order, compares content fingerprints and checks artifact access and provider continuations again. Changed source versions, permission revisions, ownership, model bindings or working edits trigger a rebuild. Images, attachments, applied history summaries and replay use the full validation path. The cache stays local to the invocation.

[Child and independent review windows](../../core/context/native/src/actors.rs) share the whole-group selection algorithm. Each retains its own history. Older reads can leave the window while failures, writes, validation commands and browser receipts stay protected. Removing earlier calls preserves the original indices used to select continuations.

## Which groups the agent can manage

| Eligible for selection | Protected or indivisible |
| --- | --- |
| Assistant replies from earlier turns | User text, system and runtime instructions, applied history summaries |
| Settled, re-readable file, directory, search, Git query and artifact results | Writes, workspace commands, unfinished exchanges and the control tool's own receipts |
| Eligible validation, browser, process query or discovery results | A failed result or an ineligible call protects the entire batch |

See [`View::manage`](../../core/context/native/src/lib.rs) and the [list of repeatable observations](../../core/context/native/src/actors.rs). Standard normally offers `manage_context` immediately. Sim normally loads it via `search_tools`. Disabling `working_context` or withholding tool access removes this option.

### Example — keep an interface description and shorten search results

The following tool arguments use illustrative IDs. Each `manage_context` call must run alone.

~~~json
{"action":"inspect"}
~~~

`inspect` lists up to 24 editable groups, newest first. Each has a short identifier, category, tool names, current estimated size and state. Single file and directory reads may include a short relative path. The list omits contents, host paths and command arguments. Page with `next_offset`. In this example A describes the interface and B and C are adjacent searches.

~~~json
{"action":"pin","revision":"ctx_rev1","groups":["g_A"]}
~~~

~~~json
{"action":"summarize","revision":"ctx_rev2","groups":["g_B","g_C"],"summary":"The importer calls saveBatch. Check for duplicate IDs before persisting."}
~~~

~~~json
{"action":"restore","revision":"ctx_rev3","groups":["g_B"]}
~~~

- `pin` protects the original. Use `unpin` before summarizing or releasing it.
- `summarize` stores one caller-written note of up to 1,200 characters for adjacent editable groups. It carries `evidence: false` and cannot span a user instruction or another protected group. A changed source invalidates the segment. `archive` or `release` temporarily omits the selected groups.
- `restore` or `recall` on any member reopens the entire segment. Restoring B here also restores C. No command runs again. Restored groups are protected against automatic removal. Read again to check current state.
- An edit checks 1–16 distinct groups before applying any change. Supply the latest returned revision. Inspect again if a new observation, a permission change or an edit invalidates it. Group IDs cannot be borrowed across sessions. The receipt returns only the action, number of affected groups, new revision and estimated net savings. Negative savings indicate a larger view.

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

The `working_context` diagnostic counts groups, manual archives, automatic omissions, summary segments and reused groups for each request. The main agent's `history_build_us` measures elapsed history lookup, validation and construction time before model inference. Counters exclude message bodies. `saved_tokens_estimate` compares against this request's history after preview formatting. Use provider usage for billing comparisons.

With resource feedback enabled, a tool result can trigger a note only when context management is available or discoverable, more than 512 estimated tokens remain and at least 512 tokens in older groups can be released. The runtime checks every eighth cycle and also every third cycle above or at 72% utilization. The model decides whether to act. The hint itself makes no additional request.

[Run usage and caching](../verification/metrics.md) · [View tests](../../core/context/native/tests/views.rs) · [User controls](../guides/context.md) · [Prompts and prefix caching](model-input.md) · [Review and evidence](verification.md)

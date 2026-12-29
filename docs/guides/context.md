---
status: current
reviewed: 2026-12-29
---

# Inspect, compress or clear session context

[简体中文](context.zh-CN.md) · [Handbook](../README.md)

**Open Context to keep working on the same task. Start a new session for an independent topic.** Clearing context, deleting a session, removing memory and recovering a checkpoint have different effects.

| What you want | Action | What remains |
| --- | --- | --- |
| Add a constraint to running work | Send it in the same conversation and check delivery | Original task and settled actions |
| Keep conclusions from a long conversation | Preview compression and review the summary before applying | Source history, latest user input and excluded material |
| Start fresh within this session | Clear context | History, files, checkpoints and long-term memory |
| Compare two approaches independently | Create two sessions. For file isolation, use different empty directories too | Existing projects and sessions stay intact |
| Correct a recurring preference | Inspect memory, directory rules and selected skills | Clearing conversation context leaves these sources in place |
| Run again from a historical step | [Preview recovery](review.md) | Current files and a separate record of the original execution |

## Read the Context panel

Open **Context** in a workspace session. Check the session and model before reading **Window composition**. Instruction and tool overhead may be unavailable before the first model request. After switching sessions, allow the matching source revision to load.

- **Session and summaries** covers retained conversation material. A visible message may be absent from the next request.
- **System instructions and tool definitions** vary with roles, models, skills, authority and loaded tools.
- **Output reservation, expected growth and counting uncertainty** help estimate available input space. Near the suggested compaction point, identify the largest contributor.
- **Run usage** sums multiple calls. Ten calls can exceed 100,000 input tokens in total even with a 32,000-token window.

## Compress safely

1. Choose **Preview compression**. The preview sends eligible history to the selected summary model, or the primary model by default. Long inputs can produce several billable requests. A preview goes beyond local counting.
2. Check that the summary preserves goals, decisions, open issues and constraints. If “tests pending” becomes “tests passed,” leave the preview unapplied.
3. Choose **Apply reviewed compression**. An expired preview, changed source or changed model requires a new preview. The selection takes effect on the next compatible model call or turn.
4. Reopen **Context** and inspect retention. A summary helps interpret history. Current file state and verification still depend on original reads and recorded outcomes.

**Automatic fitting and manual preview have different costs.** When material no longer fits, the service can omit eligible older groups locally. The agent can also pin, shorten or recall groups. Neither action automatically performs a manual summary preview. See [context management paths](../architecture/context.md).

## Clearing context and checking long-term memory

**Clear context** starts a new context epoch for future turns. A running call retains its original input. Admitted work uses the recorded epoch. API clients should check `effective_at` for `now` or `next_turn`. To remove stored messages, check the separate session deletion scope.

A fresh service enables memory retrieval with `top_k` set to 5 and automatic extraction off. Extraction governs learning from sessions. Retrieval governs whether existing notes appear in new work. Review the extraction model and which project contents may be sent before enabling it. Explicitly saved preferences can also affect later sessions.

The [memory selector](../../adapters/storage/native/src/memory/input.rs) checks frozen and current settings. Workspace memories must match the workspace. User-level memory also depends on model binding scope. Recalled notes are references and cannot grant access. See [retrieval and extraction](../architecture/memory.md) for which operations send material to a model.

## Trace an unexpected instruction

| Source | Where to look |
| --- | --- |
| User defaults | Studio settings and `config.yaml` in the service profile |
| Project overrides | Select workspace scope and inspect that project's `.zeek/config.yaml` |
| Session and task | Model, permission and mode in the composer and task details |
| Directory instructions | Applicable `AGENTS.md` files at user, profile, project and target ancestor locations |
| Local appearance | Theme, type, language and connection preferences belong to the client |

Missing workspace fields inherit user settings. Explicit `false` and supported `null` retain distinct meanings. Default changes affect later work. In-flight operations still obey tightened permissions.

Subdirectory rules cover that subtree. If a write returns `instructions_required`, that attempt has left the file unchanged. Have the acting agent read the new or changed instructions and check the write scope again.

[Context panel](../../apps/studio/src/features/conversation/ContextPanel.tsx) · [Instruction sources](../../adapters/storage/native/src/context/instructions.rs) · [Pre-write checks](../../apps/server/src/runtime/workspace/instructions.rs) · [Coordination context](../architecture/coordination.md)

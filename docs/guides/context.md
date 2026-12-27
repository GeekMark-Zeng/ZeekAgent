---
status: current
reviewed: 2026-12-27
---

# Control what reaches the next turn

[简体中文](context.zh-CN.md) · [Handbook](../README.md)

| Layer | What it affects | Where to check |
| --- | --- | --- |
| User settings | Default behavior across projects | Service data directory, `config.yaml` |
| Workspace overrides | Project model, execution, memory, search or context preferences | Project `.zeek/config.yaml` |
| Session and task | Model selection and the active task | Composer and task details |
| Desktop preferences | Theme, language, type and connection | Studio settings on this device |

Missing workspace fields inherit user values. Explicit false and permitted null values carry meaning. Removing an override restores inheritance. A change to an ordinary default applies to subsequently accepted work. Permission restrictions and pending approvals are evaluated at execution boundaries.

### Choose the right operation

- **Clarify a running task.** Add a follow-up. Watch for its delivery acknowledgement. Already completed operations remain recorded even when new instructions replace part of the plan.
- **Change topics.** Start a separate session for a separate conversation. A new goal in HyperAgent can share the conversation while retaining its own acceptance state.
- **Clear effective context.** This changes future model input. Original history, checkpoints and stored memory survive. Running and previously admitted work retain their context generation. For API clients, use the observed revision and check `effective_at`.
- **Remove a stored fact.** Review memory separately. Clearing active context does not delete persistent memory or external copies.

### When a conversation grows

Studio shows a view of the conversation. The service assembles a model input separately and can retain summaries and references to older material. Check the context view to see which sources actually contributed. Shared windows must leave room for output. Use provider-reported input, output and cache data when comparing calls.

Background cleanup can drop reproducible task copies after safe settlement. Active leases, running processes, unresolved effects and durable snapshot dependencies still need protection. See [recovery](recovery.md).

### Directory instructions

The service resolves user and profile instructions, project rules and the ancestors of an affected path. A nested `AGENTS.md` applies below its own folder. Instructions can narrow how an agent works, but cannot grant a filesystem permission. Only the acting agent’s own eligible view counts as having received a rule.

If an applicable file changes or appears before a write, the operation can return `instructions_required` without changing files. Read the updated rule, check the requested change and retry only when permitted. See [rule selection](../../adapters/storage/native/src/context/instructions.rs) and [write checks](../../apps/server/src/runtime/workspace/instructions.rs).

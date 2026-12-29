---
status: current
reviewed: 2026-12-29
---

# ZeekAgent handbook

[简体中文](README.zh-CN.md) · [Project home](../README.md) · [Full index](INDEX.md) · [Historical records](archive/INDEX.md)

**First visit?** [Start Studio](../README.md#start-on-windows-x64) → [Connect a model](guides/providers-and-models.md) → [Complete a read-only task](guides/studio-client.md)

[Modes](#choose-how-to-work) · [Architecture](#follow-a-run) · [Studio](#use-studio) · [Integration](#develop-and-integrate) · [Verification and recovery](#verify-and-recover)

## Choose how to work

| Your goal | Select | What to inspect |
| --- | --- | --- |
| Edit a project and delegate as needed | [Standard](architecture/standard.md) | Review depends on actions, risk and scope |
| Request independent review | [Standard + Goal](architecture/verification.md) | Current evidence for each requirement |
| Let one agent test, fix and finish | [Sim](architecture/minimal.md) | Changes, test receipts and coverage gaps |

[Compare execution paths](architecture/execution.md) · [Set the mode in Studio](guides/studio-client.md#select-the-mode-before-sending)

**Working across projects?** Discuss the work with [HyperAgent](guides/hyperagent.md) and assign it by workspace. The chosen mode applies to the workspace agent.

## Follow a run

| Read in order | Questions answered |
| --- | --- |
| [System architecture](architecture/system.md) → [Rust service](architecture/core-service-rust.md) | How does Studio submit a message? How does the service queue, persist and recover work? |
| [Execution loop](architecture/execution.md) → [Prompts and tools](architecture/model-input.md) | Who chooses the next step? Why do model requests see different tools? |
| [Context management](architecture/context.md) → [Long-term memory](architecture/memory.md) | Which groups survive? What happens near capacity? Which actions add requests? |
| [Access and isolation](architecture/tools.md) → [Evidence](architecture/evidence.md) | When can a file change? Where does a command run? Can earlier results be reused? |
| [Coordination](architecture/coordination.md) → [Formal review](architecture/verification.md) | Who owns the work and handoffs? Why can passing tests still leave work blocked? |

## Use Studio

- **Manage conversations** · [Workspace sessions](guides/studio-client.md) · [Compress or clear context](guides/context.md) · [Coordination and work orders](guides/hyperagent.md)
- **Check a change** · [Diffs, checkpoints and replay](guides/review.md) · [Connection and task troubleshooting](guides/troubleshooting.md)
- **Reuse a process** · [Agents, skills, MCP and workflows](guides/automation.md) · [Run MCP in isolation](guides/mcp-container.md)

## Develop and integrate

| Task | Starting points |
| --- | --- |
| Find and build the code | [Repository map](overview/project-structure.md) · [Desktop development](guides/studio-development.md) · [Standalone service](guides/core-service.md) |
| Call the API or subscribe | [HTTP basics](reference/api/api-reference.md) · [Operations](reference/api/operations.md) · [Fields](reference/api/api-models.md) · [Event replay](reference/api/api-events.md) |
| Maintain boundaries | [Desktop bridge](reference/studio-ipc.md) · [Register tools](implementation/core-service/tool-contracts.md) · [Maintain OpenAPI](reference/api/openapi/README.md) |
| Maintain the repository | [Dependencies](reference/third-party.md) · [Scope decisions](roadmap/decisions.md) · [Bilingual publishing](STRUCTURE.md) |

## Verify and recover

- [Choose tests](verification/README.md) · [Coding metrics](verification/metrics.md) · [Reproduce load](verification/workloads.md) · [Stability results](verification/stability.md)
- **Development trials** · [Meeting rooms](verification/results.md) · [Inventory](verification/stock.md) → [Same-model comparison](verification/stock-astra.md) → [Goal and dispatch follow-up](verification/stock-closure.md)
- **Local data** · [Files and logs](guides/development-artifacts.md) · [Choose a recovery path](guides/recovery.md) · [Native backups](guides/native-recovery.md)
- **Release and cutover** · [Compatibility](verification/rust-port.md) · [Release checklist](roadmap/core-service-rust-migration.md) · [Read-only import check](guides/profile-migration.md) → [Switch and roll back](guides/profile-cutover.md)

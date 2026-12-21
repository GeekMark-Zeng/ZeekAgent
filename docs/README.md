---
status: current
reviewed: 2026-12-22
---

# ZeekAgent handbook

[简体中文](README.zh-CN.md)

[Project home](../README.md) · [All pages](INDEX.md) · [Verification notes](archive/INDEX.md)

## Use Studio

| Start with a question | Next step |
| --- | --- |
| How do I open my first project? | [First session](guides/studio-client.md) → [Connect a model](guides/providers-and-models.md) |
| Should I work on one folder or several? | [Coordinate workspaces](guides/hyperagent.md) |
| How do I change topics or clear context? | [Context, memory and settings](guides/context.md) |
| What changed, and can I return to an earlier point? | [Review a task](guides/review.md) |
| Can I automate the same review? | [Agents, skills, MCP and workflows](guides/automation.md) |
| Why is Studio waiting? | [Troubleshooting](guides/troubleshooting.md) |

## Develop and operate

- [Repository map](overview/project-structure.md) → [Build Studio](guides/studio-development.md) or [run CoreService alone](guides/core-service.md).
- [System boundaries](architecture/system.md) → [Execution and context](architecture/execution.md) → [Verification](architecture/verification.md).
- CoreService 2.0 · [Rust architecture](architecture/core-service-rust.md) → [Phases, acceptance and rollback](roadmap/core-service-rust-migration.md) → [Verification record](verification/rust-port.md).
- [Storage and recovery](guides/recovery.md) · [Development files](guides/development-artifacts.md) · [Test matrix](verification/README.md).
- [HTTP API](reference/api/api-reference.md) · [Events](reference/api/api-events.md) · [Desktop bridge](reference/studio-ipc.md).
- [Decisions](roadmap/decisions.md) · [Third-party dependencies](reference/third-party.md) · [Maintain the handbook](STRUCTURE.md).

---
status: current
reviewed: 2026-12-27
---

# CoreService compatibility record

[简体中文](rust-port.zh-CN.md) · [Handbook](../README.md)

Use the matrix to decide which claim a check supports. A contract match proves that clients can address an operation. An end-to-end test must still demonstrate its effects and failure cases.

## Public surface

[Compare the client and server](../../tooling/development/service-inventory.mjs) with the [frozen release inventory](../../evals/scenarios/core-service-v1.json). The inventory contains 196 paths, 243 operations, 546 schemas and 42 event types. The checker compares route identifiers, parameters and canonical definitions. It accepts only reviewed differences for historical SDK metadata, the harness policy revision, the workflow step description and the optional desktop reset entry. Run `npm run check:contracts` from the root.

## Behavior and limits

| Area | Evidence | What remains out of scope |
| --- | --- | --- |
| History | [Reader and export](../../adapters/storage/history-rs/) use versioned fixtures and compare the historical projection, including document and owner references. | A verified import does not grant permission to resume arbitrary old side effects. |
| Permissions | [Directory rules](../../tests/compatibility/providers/instructions.test.mjs) exercise the source and destination of an exact-byte copy, nested scope, size and identity. | External user home directories must be explicitly trusted. |
| Providers | [Protocol replays](../../tests/compatibility/providers/) verify request shape, streamed responses, models, tools, configuration and refusal paths without sending a paid prompt. | Local replays cannot certify accounts, regions or third-party availability. See [provider prerequisites](../guides/providers-and-models.md). |
| Execution | [Native runtime](../../core/runtime/) holds the user input, tool journal and resume cursor. [Live results](results.md) separate the CLI checks from the formal outcome. | Sim has no mandatory review. Its final answer alone does not establish product correctness. |
| Coordination | [Local integration](../../tests/compatibility/coordination/) checks dispatch, ownership, user replies, transfer and reporting. | A planning request alone proves neither dispatch nor execution. |
| Restoration | [Runtime checks](../../tests/compatibility/runtime/) exercise interrupted, paused, failed and historical runs. | Opening a preview makes no changes. A replay can incur new usage and must be confirmed separately. |
| Desktop | [Desktop checks](../../tests/client/) include startup, service ownership, provider selection, migration preview and Windows packaging. | A development launch cannot qualify a different installer. |

## Restore safely

`Chosen checkpoint → impact preview → revalidate current authority and files → continue or start a separate replay`

- A paused run can continue only on a valid cursor. The run and previous effects retain their identity across a service restart. An unknown external outcome is reconciled first.
- A completed historical task can be replayed as a new run. The historical run remains readable. A stale preview, changed workspace, closed objective or exhausted review allowance cannot silently grant new execution.
- Recovery tests use isolated databases and projects. Never confirm a paid historical replay merely to inspect the list. [Recovery instructions](../guides/recovery.md) cover the offline data path.

[Current service](../architecture/core-service-rust.md) · [Load measurements](stability.md) · [Release checklist](../roadmap/core-service-rust-migration.md)

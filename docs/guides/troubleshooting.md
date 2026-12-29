---
status: current
reviewed: 2026-12-29
---

# Troubleshoot startup and task execution

[简体中文](troubleshooting.zh-CN.md) · [Handbook](../README.md)

**Locate the last successful stage.** For a missing window start with the launcher terminal. For a connection failure inspect the active profile and service log. For accepted work inspect its latest workspace record. If an outcome is uncertain, keep the record and check the destination before risking duplicate writes or charges.

[Startup and connection](#startup-and-connection) · [Work has not started](#work-has-not-started) · [Models and tools](#models-and-tools) · [Delivery and recovery](#delivery-and-recovery)

## Startup and connection

| Symptom | First action | Confirmation |
| --- | --- | --- |
| `ENOENT … package.json` | Find the root containing both `package.json` and `Cargo.toml` | Run `npm run desktop:dev` there |
| PowerShell rejects `npm.ps1` | Substitute `npm.cmd` for `npm` | Leave the system execution policy intact |
| Electron missing | Start with `npm run setup` or restore just the binary with `npm run setup:electron` | The [launcher](studio-development.md) can prepare the service |
| Port 1420 in use | Check the previous development window and exit normally | Vite can start on its own port |
| Fetch reports `bad port` | Built-in services and snapshot previews filter [restricted dynamic ports](../../contracts/api/fetch-blocked-ports.json). Choose an allowed port for an external service | Recheck the service address |
| Cannot connect | Under Settings → General → Manage connection inspect mode, profile and [logs](development-artifacts.md) | Look for `service_ready` for a built-in service or [check the actual endpoint](core-service.md) for an external service |
| Profile busy or incompatible | Identify the current writer. For an older profile use [offline checks](profile-migration.md). For a switched profile inspect the [binding](profile-cutover.md) first | Keep the original entry, paired sibling and programs in place |

## Work has not started

1. **Sending.** Check whether the service received the request. If a turn exists, open it first.
2. **A HyperAgent plan only.** Check the objective, recipient workspace, authorization at submission and pending decisions. [Planning and dispatch](hyperagent.md) are separate stages.
3. **Queued.** Inspect the working copy, active work in the same workspace, questions, approvals and pending processes before checking [scheduling and capacity](../architecture/core-service-rust.md#why-a-ready-working-copy-may-still-wait). More model slots cannot resolve file ownership conflicts.
4. **Write permission but no write.** Check scope, subdirectories, file version and directory instructions. Read current rules after `instructions_required`. Avoid raising permissions just to dismiss a warning.

## Models and tools

| Symptom | Next step |
| --- | --- |
| Discovery works but requests fail | Check [protocol, deployment name, identity and proxy](providers-and-models.md). Model tests may incur charges |
| Chat works but tools are scarce | Check [capabilities and mode](../architecture/model-input.md). Sim loads tools on demand. Unbound sessions also have a restricted set |
| Context cannot fit | Inspect [window composition](context.md), reserved output and protected input before considering compression preview |
| Repeated failures pause a task | Inspect the arguments, error and file state. Determine whether to change the input, fix the product or clear a prerequisite |
| Model outcome unknown | Inspect the originating session. The provider may have processed a call with no local receipt. Older records may lack a precise reason |

## Delivery and recovery

**Tests passed but the objective is open.** Open [Checkpoints](review.md) for the matching task and revision. Check ownership of all original requirements, input versions, named assertions and outstanding independent checks. Missing references and confirmed defects take [different paths](../architecture/verification.md).

**Deletion is waiting.** Check active operations, processes still stopping and missing receipts. Reconcile uncertain outcomes against the actual destination. Preserve evidence instead of removing a profile to stop a task.

**Reporting a problem.** Include the build, mode, time, redacted error, reproduction steps and expected and actual outcomes. Remove credentials, raw prompts and private project content.

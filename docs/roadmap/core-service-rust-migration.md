---
status: current
reviewed: 2026-12-27
---

# Release checks and rollback

[简体中文](core-service-rust-migration.zh-CN.md) · [Handbook](../README.md)

Use this checklist to decide whether one build can replace another. The [architecture](../architecture/core-service-rust.md) explains the running service. [Verification records](../verification/rust-port.md) distinguish tested scenarios, unavailable combinations and outstanding work. A successful software build never switches a database.

## A–I in the current tree

| Stage | Implementation | Acceptance | If a check fails |
| --- | --- | --- | --- |
| A · Public behavior | [Frozen inventory](../../evals/scenarios/core-service-v1.json) and [comparison](../../tooling/development/service-inventory.mjs) | Compare routes, parameters, schemas, events and client bindings. Review the exact differences. | Stop publication and retain the last matching bundle. |
| B · Host and persistence | [API](../../adapters/api/native/), [storage](../../adapters/storage/native/) and [scheduler](../../core/scheduler/) | Repeated requests are idempotent. Stale writes, lost leases and conflicting writers cannot publish. | Stop the affected service and preserve its journal. |
| C · Providers | [Model API](../../core/models/) and [adapters](../../adapters/models/native/) | Exercise streaming, tools, usage, refusal and cancellation on local endpoints. Verify the actual route separately. | Keep the previous provider settings. Reconcile unknown results before resending. |
| D · Execution | [Security](../../core/security/native/), [sandbox](../../adapters/sandbox/native/), [browser](../../adapters/browser/native/) | Unauthorized paths, changed inputs and mismatched approvals are rejected. Child processes and previews have an owner. | Stop issuing new work. Settle processes and revoke affected access. |
| E · Runtime | [Cursor](../../core/runtime/) and [context](../../core/context/native/) | Replay a suspended tool step without duplicating an effect. Check isolation and the final response boundary. | Keep the original checkpoint and mode. |
| F · Review | [Assessment](../../core/verification/native/) and [review host](../../apps/server/src/review.rs) | Reuse only current observations. Preserve failed, blocked and stale results. Sim ends autonomously. | Retain the original report. Collect missing evidence only within authority. |
| G · Coordination | [Work orders](../../adapters/storage/native/src/hyper/), [delegation](../../core/delegation/native/) and [workflows](../../core/workflows/native/) | Chat, clarification, assignment, adoption, handoff and cancellation keep independent ownership. | Pause dispatch and reconcile the affected order. |
| H · Data | [Migration CLI](../../tooling/migration/native/) and [historical layouts](../../adapters/storage/history-rs/) | Verify the stopped source, import separately, compare the read-only preview and rehearse the return route. | Keep the original files and use the recorded recovery procedure. |
| I · Desktop | [Packaging](../../tooling/packaging/) and [supervision](../../apps/supervisor/) | Check the actual Windows image, application startup, checkpoints, simultaneous requests and clean exit. | Restore the previously verified program and matching profile only through a valid binding. |

## Compare builds fairly

Run the [same workloads](../verification/README.md) with the same host, timeouts, fixture revision, permissions and execution limits. Alternate at least three paired runs for a performance claim. Report failures and take the median of the per-run figures. A historic comparison is only a reference.

| Metric | Earlier Windows reference | Target |
| --- | ---: | ---: |
| 24-slot elapsed time | 41.25 s | ≤ 30 s |
| Write queue P95 | 859.21 ms | ≤ 300 ms |
| Work order claim P95 | 971.19 ms | ≤ 400 ms |
| Peak service working set | 403.86 MiB | ≤ 200 MiB |
| Service working set after release | 341.09 MiB | ≤ 150 MiB |
| Two-window expansion P95 | 61.7 ms | ≤ 60 ms |
| Two-window detail load P95 | 154.5 ms | ≤ 100 ms |

1. Use `npm run eval:load` for two objectives of 14 orders each. Require 24 running tasks, 10 simultaneous model requests, 28 completed orders, 142 local requests and one final notice per objective. Retain the 120 s business and 200 s process limits.
2. Use `npm run eval:load -- --endurance` for 40 rounds of ten orders. Restart after round 20. Check release, integrity, foreign keys, heap allocation, working set, handles and threads. The separately deferred 24-hour run requires `--day`.
3. Use `npm run eval:load -- --studio` with the packaged desktop. Review both foreground response and background work. Include the browser process tree when describing memory costs.
4. Keep the [live task](../verification/results.md) separate from controlled load. Use a new empty workspace and independent session for each mode. Report model, permissions, elapsed time, usage, tool results, repairs, verification and fresh product checks. No unknown usage may be counted as zero.

## Before a switch

Record both build identities, the current profile digest and the independently verified recovery route. Inspect unresolved external operations before starting either program. After switching, verify the selected workspaces, sessions, checkpoints and model bindings. A source-control merge does not switch a profile. Follow the [offline recovery guide](../guides/recovery.md) for data.

[Scope decisions](decisions.md) · [Stability measurements](../verification/stability.md)

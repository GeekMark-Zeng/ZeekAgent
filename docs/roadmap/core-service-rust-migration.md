---
status: current
reviewed: 2026-12-29
---

# Release checks and rollback

[简体中文](core-service-rust-migration.zh-CN.md) · [Handbook](../README.md)

Use this checklist to decide whether one build can replace another. The [architecture](../architecture/core-service-rust.md) explains the running service. [Verification records](../verification/rust-port.md) distinguish tested scenarios, unavailable combinations and outstanding work. A successful software build never switches a database.

## Identify the change first

| Risk | Check first | Preserve |
| --- | --- | --- |
| Studio and service disagree | [API and events](../reference/api/api-reference.md), advertised capabilities and the actual packaged files | Both versions, contract differences and a reproducible request and response |
| Tools, review or continuation behave differently | Compare [Standard](../architecture/standard.md), [Sim](../architecture/minimal.md) and [Goal](../architecture/verification.md) on isolated profiles | Original request, effective policies, ownership, checkpoints, effects and unresolved outcomes |
| History or credentials need conversion | Distinguish [native backups](../guides/native-recovery.md) from [historical import](../guides/profile-migration.md) | Source data, matching executables, verified backups and binding state |

Use the affected rows below. For a full release, also check the [desktop package](../guides/studio-development.md), [performance targets](#compare-builds-fairly) and [rollback conditions](#before-a-switch).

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

Run the [same workloads](../verification/workloads.md) with the same host, timeouts, fixture revision, permissions and execution limits. Alternate at least three paired runs for a performance claim. Report failures and take the median of the per-run figures. A historic comparison is only a reference.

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
3. Run `npm run eval:load -- --studio` for two windows with background work. Include the browser process tree in memory figures. The driver runs offscreen, so check foreground input using the [desktop procedure](../verification/README.md#validate-the-real-desktop).
4. Separate [live tasks](../verification/results.md) from controlled load. Use a fresh session and empty workspace per mode. [Compare metrics](../verification/metrics.md) with model, permissions, time, usage, tools, repairs, verification and independent checks. Keep missing counts unknown.

## Before a switch

1. **Check offline.** Record both build identities, profile digests and a verified return path. Resolve unknown external effects before starting either version. Merging code does not move a profile.
2. **Use the matching procedure.** For an existing native store, follow [backup and restore](../guides/native-recovery.md). For a historical source, verify the read-only comparison and use [cutover and rollback](../guides/profile-cutover.md) to activate one writer.
3. **Observe before committing.** Verify workspaces, sessions, checkpoints and model bindings. During historical cutover, automated rollback requires an intact binding, an open observation period and proof of zero writes and external effects. Completing observation permanently closes that route.

If writes or external effects remain uncertain, stop, preserve the state and consult the [recovery guide](../guides/recovery.md).

[Scope decisions](decisions.md) · [Stability measurements](../verification/stability.md)

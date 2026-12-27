---
status: current
reviewed: 2026-12-27
---

# Register a tool safely

[简体中文](tool-contracts.zh-CN.md) · [Handbook](../../README.md)

1. Define typed arguments in the [tool catalog](../../../core/tools/src/definitions.rs). For multi-stage assignments, check names, dependencies, file ownership and review rules against the [module contract](../../../core/tools/src/pipeline.rs).
2. Keep discovery, direct invocation and minimal aliases together in [Surface](../../../core/tools/src/lib.rs). The [service](../../../apps/server/src/runtime/tools.rs) resolves the request again before dispatch. A schema alone cannot grant access.
3. Apply the same permission checks to discovered tools and aliases. Resolve file versions within the current request. Honor the parent assignment's paths and privileges.
4. Record observed results separately from model suggestions. When execution status is unknown, reconcile its original operation before repeating it.

Try the [two-owner module plan](../../../resources/workflows/module-pipeline.json) with `cargo test --locked -p zeekagent-delegation --test pipeline`. The example declares two local checks and one shared check. It is never installed into a user profile.

Use `cargo test -p zeekagent-tools` for [tool contracts](../../../core/tools/tests/) and `cargo test -p zeekagent-storage --test delegations` for [module ownership](../../../adapters/storage/native/tests/delegations/modules.rs). Check [isolation](../../architecture/tools.md) before enabling execution.

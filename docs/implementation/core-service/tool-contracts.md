---
status: current
reviewed: 2026-12-29
---

# Register a tool safely

[简体中文](tool-contracts.zh-CN.md) · [Handbook](../../README.md)

Start with the visible name, authority needed at execution, affected resources and how to reconcile a failure. Trace an existing tool before adding one.

## Follow a file read

| Stage | Standard | Sim |
| --- | --- | --- |
| Model call | `read_file` with `path` | `read` with `path` |
| Resolution | Validate the offered canonical name | Accept one selector. `directory` resolves to `list_directory` and `artifact_id` requires loading `read_artifact` |
| Execution | Check workspace or external read authority, path and actor | Enforce the same underlying capability and ownership |
| Result | Record content, failure state and revision against the call | Keep the same observations. The model copy can also carry a short reference |

Supplying both `directory` and `path` is ambiguous and must fail before dispatch. If access is withdrawn after discovery, the earlier definition cannot authorize execution.

## Adding or changing a tool

1. Define typed arguments in the [tool catalog](../../../core/tools/src/definitions.rs). For multi-stage assignments, check names, dependencies, file ownership and review rules against the [module contract](../../../core/tools/src/pipeline.rs).
2. Keep discovery, direct invocation and minimal aliases together in [Surface](../../../core/tools/src/lib.rs). The [service](../../../apps/server/src/runtime/tools.rs) resolves the request again before dispatch. A schema alone cannot grant access.
3. Apply the same permission checks to discovered tools and aliases. Resolve file versions within the current request. Honor the parent assignment's paths and privileges.
4. Record observed results separately from model suggestions. When execution status is unknown, reconcile its original operation before repeating it.

Check the [actor's effective tools](../../../adapters/storage/native/src/configuration/resources/agents.rs), [current access filters](../../../core/runtime/src/input.rs) and both harness selections. Extensions cannot shadow built-in operations. Be able to explain discovery, invocation and what happens when authority is lost.

## Select regression cases

| Condition | Expected result |
| --- | --- |
| Exact discovery succeeds | Matching mode and schema. Subsequent requests expose a newly discovered tool only after loading |
| Stale revision, wrong directory or ambiguous selector | Reject before execution, leaving files and authority unchanged |
| Tool failure or interrupted process | Record actual outcomes and leave unknown effects for reconciliation |
| Resume from a checkpoint | Recheck authority, arguments and revision. Settled writes cannot be repeated |

Try the [two-owner module plan](../../../resources/workflows/module-pipeline.json) with `cargo test --locked -p zeekagent-delegation --test pipeline`. The example declares two local checks and one shared check. It is never installed into a user profile.

Use `cargo test --locked -p zeekagent-tools` for [tool contracts](../../../core/tools/tests/) and `cargo test --locked -p zeekagent-storage --test delegations` for [module ownership](../../../adapters/storage/native/tests/delegations/modules.rs). Check [isolation](../../architecture/tools.md) before enabling execution.

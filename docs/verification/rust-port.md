---
status: current
reviewed: 2026-12-22
---

# Verification record for the native CoreService

[简体中文](rust-port.zh-CN.md) · [Handbook](../README.md) · [Migration criteria](../roadmap/core-service-rust-migration.md) · [Architecture](../architecture/core-service-rust.md)

**The live service has not switched.** These results distinguish candidate components, the legacy baseline and end-to-end release checks. The candidate uses separate data and never mirrors outbound requests.

## A · Baseline and four prototypes

The reference client and service are at `0da4f39`. Commit `916cacd` freezes the [compatibility inventory](../../evals/scenarios/core-service-v1.json) and instruments the load test. Commit `7d84a2b` introduces six Rust modules. The environment used Windows x64, Rust 1.100.0, Python 3.12.16, Electron 45.7.0 and isolated test directories. Of the 909 legacy Python test files, 801 imported product modules directly. File triage is for planning only and supplies no pass rate.

| Check | Demonstrated | Still unproven |
| --- | --- | --- |
| Interfaces | Legacy service, contract and SDK agree on 196 paths and 243 operations. The inventory fingerprints 546 schemas, 42 event types, CLI, IPC and execution contracts. | Per-operation candidate behavior. |
| Recovery | Stop the legacy service after a write, question and accepted answer. Import 19 checkpoints, 82 pending writes and one confirmed write. Rust correlates two interrupts for one question and settles one tool result. Restart and repeated import do not repeat it. | Arbitrary resumptions, pending approval conversion and full migration. |
| Models | Controlled loopback Responses streams exercise concurrent tools, split Unicode, metering, truncation, refusal and conflicting terminal states. Only clean completion produces candidates for validation. | Live availability, billing and full protocol coverage. |
| Isolation | A native Windows container runs an authorized action. Checks cover escapes, loopback denial, revocation, expiry, process-tree cleanup and protection of unknown outcomes. | Permission parity for all tools, cloud identities and handoffs. |
| Writes | A Rust writer thread handles 24 contenders for one conditional update, rollback, snapshots, disconnect, worker failure and slow subscribers. | End-to-end Rust performance at 24 executions. |

The integrated Rust run passed 84 checks covering models (32), policy (13), Windows isolation (17), recovery (14) and writes (8). Cross-review led to fixes for duplicate or incomplete events, overwritten refusals, mismatched message and continuation identities, source path aliases, broken restore markers and stalled subscribers. Commit `edec382` separately fixed legacy Anthropic schema conversion while preserving local validation. Its transport test used controlled responses.

### Legacy workload at 24 executions

The initial and diagnostic runs both reached 120 seconds. Two browser orders lacked the paired process launcher in the diagnostic run, while the other 26 succeeded. The [load entry](../../evals/runners/load.mjs) now checks prerequisites and the test fails immediately on terminal run failures. Restoring the matching runtime yielded a successful 40.47-second check before three consecutive runs with the complete instrumentation.

| Run | Elapsed | App queue P95 | App write gate total | Business transaction P95 | Claim P95 | Peak working set | After release |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 39.31 s | 774.53 ms | 35.65 s | 47.77 ms | 1051.01 ms | 389.29 MiB | 343.00 MiB |
| 2 | 36.57 s | 633.73 ms | 33.03 s | 42.65 ms | 1109.50 ms | 400.16 MiB | 342.78 MiB |
| 3 | 36.66 s | 746.91 ms | 33.22 s | 41.04 ms | 847.38 ms | 403.38 MiB | 340.73 MiB |

Each run used two goals of 14 orders each, reached 24 execution slots and 10 model slots and made 142 local requests. All 84/84 orders passed with independent closure and a unique notification per goal. Business and process deadlines remained 120/200 seconds. The application gate includes checkout and can release before bulk commits. Business transactions span successful `BEGIN IMMEDIATE` to commit acknowledgement and exclude independent checkpoint writes. The intervals overlap and cannot be summed.

### Reproduction and rollback

Use Windows native isolation, the project Node installation, a locked Python test environment and the [desktop runtime](../guides/studio-development.md). Legacy fixtures and comparisons need the old toolchain. Run in fresh test directories with external models disabled.

~~~powershell
.\.venv\Scripts\python.exe -m tooling.rust_inventory
.\.venv\Scripts\python.exe -m tooling.rust_inventory --checklist
npm run eval:load
cargo test --locked -p zeekagent-storage --test writer
cargo test --locked -p zeekagent-history --features legacy-fixtures
cargo test --locked -p zeekagent-sandbox -p zeekagent-security -p zeekagent-models
~~~

Stop candidate entry points and verify process cleanup. Preserve unresolved operations and failure material. The incumbent keeps its original directory. Never promote a prototype database or overwrite later writes with a stale backup.

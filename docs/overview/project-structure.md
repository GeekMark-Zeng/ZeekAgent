---
status: current
reviewed: 2026-12-29
---

# Repository map

[简体中文](project-structure.zh-CN.md) · [Handbook](../README.md)

**Run development commands from the repository root.** Follow the [build guide](../guides/studio-development.md) to install prerequisites. Run `npm run setup` on a fresh checkout, then `npm start` for everyday use. For native service work alone use `npm run core:setup`. Both builds use root lockfiles for [npm](../../package-lock.json) and [Cargo](../../Cargo.lock).

## Find the implementation by symptom

| Question | Start with | Follow through |
| --- | --- | --- |
| Why did the tools change with the mode? | [Standard](../../harnesses/standard/native/src/lib.rs) and [Sim](../../harnesses/minimal/native/src/lib.rs) | [Tool aliases](../../core/tools/src/lib.rs) → [projection tests](../../core/runtime/tests/projection.rs) |
| Why is an earlier read absent from the next request? | [History sources](../../adapters/storage/native/src/inference/context.rs) | [View selection](../../core/context/native/src/project.rs) → [model input](../../core/runtime/src/input.rs) |
| Why did execution finish without acceptance? | [Delivery checks](../../apps/server/src/runtime/journal.rs) | [Review decision](../../core/verification/native/src/decision.rs) → [supplemental tests](../../tests/compatibility/runtime/goal-supplement.test.mjs) |
| Why has an assigned order not started? | [Dispatch conditions](../../adapters/storage/native/src/hyper/dispatch.rs) | [Claim conditions](../../adapters/storage/native/src/execution/queue.rs) → [workers](../../apps/server/src/workers.rs) |
| Why is a service field missing in the client? | [API contract](../../contracts/api/) | [Generation](../reference/api/openapi/README.md) → [SDK](../../packages/client-sdk/) → [UI state](../../packages/client-core/) |

## How the pieces fit

The diagram follows major calls. Offline maintenance runs separately. Stop and inspect the service as described in the [recovery guide](../guides/recovery.md) before changing stored data.

~~~mermaid
flowchart TD
  S[Studio views] --> B[Client bridge]
  B -->|Scoped IPC| D[Electron host]
  D -->|HTTP and events| R[Server assembly]
  C[Local CLI] --> R
  R --> T[Task runtime]
  T --> P[Mode policy]
  R --> A[Model and tools]
  R --> J[Storage]
  O[Offline tools] --> J
~~~

### Applications

| Path | Responsibility |
| --- | --- |
| [apps/studio](../../apps/studio/) | React views and local UI state |
| [apps/desktop](../../apps/desktop/) | Electron host, sandboxed preload, service supervision and isolated browser |
| [apps/server](../../apps/server/) | Composes the runtime, API, workers, storage and review policy |
| [apps/cli](../../apps/cli/) | Native loopback client and offline model adapter inspection |
| [apps/supervisor](../../apps/supervisor/) | Studio service ownership, readiness and shutdown |

### Client and contracts

| Path | Responsibility |
| --- | --- |
| [packages/client-core](../../packages/client-core/) | Caching, stream updates, pagination and reconnection |
| [packages/client-sdk](../../packages/client-sdk/) | Service protocol, generated types and request validators |
| [packages/desktop-bridge](../../packages/desktop-bridge/) | Renderer access to the controlled host interface |
| [packages/design-system](../../packages/design-system/) | Shared controls, icons, translations and theme tokens |
| [contracts](../../contracts/) | OpenAPI, events, runtime, IPC, tool inputs and evidence schemas |

### Core, policies and effects

| Path | Responsibility |
| --- | --- |
| [core](../../core/) | Domain types, scheduling, cancellation, security, coordination, context, memory, review and workflow rules |
| [harnesses](../../harnesses/) | Standard and Sim strategies select from admitted capabilities |
| [adapters](../../adapters/) | Rust HTTP, persistence, credentials, model, browser, file, process, network and MCP adapters |
| [resources](../../resources/) | Roles, skills, prompts, sample workflows, provider and native assets |

### Development, testing and maintenance

| Path | Responsibility |
| --- | --- |
| [tests](../../tests/) | Contract, module, integration, compatibility, end-to-end and load tests |
| [evals](../../evals/) | Isolated scenarios, runners and independent scoring |
| [tooling](../../tooling/) | Development commands, builds, packaging, code generation and dependency checks |
| [tooling/migration/native](../../tooling/migration/native/) | Offline export, import, recovery and binding of a reviewed profile |
| [experiments](../../experiments/) | Standalone design experiments excluded from builds |

## Changing an implementation

- **UI changes** should retain client state and the [IPC contract](../../contracts/ipc/). React views reach host capabilities through a restricted bridge. [Import checks](../../tooling/development/check-client-imports.mjs) cover the four shared client packages and IPC contracts, skipping generated directories.
- **Execution strategy changes** start by separating the [cursor](../../core/runtime/src/state.rs), [host](../../apps/server/src/runtime/) and [kernel](../../core/kernel/native/). Exercise stale generations, waits, cancellation, unknown effects, recovery and evidence ownership. Follow the [registration guide](../implementation/core-service/tool-contracts.md) when adding tools.
- **Storage and model adapters** keep external dependencies at the boundary. Core and execution policies avoid direct storage, transport and platform drivers. Adapters cannot depend back on applications. [Rust dependency checks](../../tooling/development/check-rust-architecture.mjs) cover workspace declarations including target and build dependencies. They cannot inspect the full transitive graph of external packages.
- **Moving to another language** starts with a stable protocol and behavioral fixtures. `npm run check:contracts` verifies generated output and the service inventory. `npm run check:architecture` checks shared packages and [Cargo workspace](../../Cargo.toml) boundaries. `npm run ci:architecture` also runs entry-point tests. Use [compatibility replays](../../tests/compatibility/) to verify actual behavior in a separate service process.

[Build and debug](../guides/studio-development.md) · [Verification](../verification/README.md) · [Local files](../guides/development-artifacts.md)

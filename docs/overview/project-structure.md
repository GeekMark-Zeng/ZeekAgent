---
status: current
reviewed: 2026-12-27
---

# Repository map

[简体中文](project-structure.zh-CN.md) · [Handbook](../README.md)

Run `npm start` from the root. Use `npm run setup` for the client and `npm run core:setup` for the native service. npm and Cargo use the root lockfiles. The [offline utility](../../tooling/migration/native/) exports prior data. The [compatibility tests](../../tests/compatibility/) use private service processes and local protocol fixtures.

~~~mermaid
flowchart LR
  UI[Studio] --> Client[client-core]
  Client --> SDK[client-sdk]
  UI --> Bridge[desktop-bridge]
  Bridge --> Host[Electron]
  Host -->|HTTP / SSE| Server[Server]
  CLI[CLI] --> Server
  Server --> Engine[Rust execution host]
  Engine --> Kernel[Runtime and scheduler]
  Engine --> Policy[Harness]
  Engine --> Review[Verification]
  Engine --> Store[Native storage]
  Engine --> Drivers[Models, sandbox, browser]
  Supervisor[Studio supervisor] --> Server
  Offline[Offline migration] --> Store
  Contracts[Contracts] -.-> SDK
  Contracts -.-> Server
~~~

| Path | Responsibility |
| --- | --- |
| [apps/studio](../../apps/studio/) | React views and local UI state |
| [apps/desktop](../../apps/desktop/) | Electron host, sandboxed preload, service supervision and isolated browser |
| [apps/server](../../apps/server/) | Composes the runtime, API, workers, storage and review policy |
| [apps/cli](../../apps/cli/) | Native loopback client and offline model adapter inspection |
| [apps/supervisor](../../apps/supervisor/) | Studio service ownership, readiness and shutdown |
| [tooling/migration/native](../../tooling/migration/native/) | Offline export, import, recovery and binding of a reviewed profile |
| [packages/client-core](../../packages/client-core/) | Caching, stream updates, pagination and reconnection |
| [packages/client-sdk](../../packages/client-sdk/) | Service protocol, generated types and request validators |
| [packages/desktop-bridge](../../packages/desktop-bridge/) | Renderer access to the controlled host interface |
| [packages/design-system](../../packages/design-system/) | Shared controls, icons, translations and theme tokens |
| [contracts](../../contracts/) | OpenAPI, events, runtime, IPC, tool inputs and evidence schemas |
| [core](../../core/) | Domain types, scheduling, cancellation, security, coordination, context, memory, review and workflow rules |
| [harnesses](../../harnesses/) | Standard and minimal strategies select from admitted capabilities |
| [adapters](../../adapters/) | Rust HTTP, persistence, credentials, model, browser, file, process, network and MCP adapters |
| [resources](../../resources/) | Roles, skills, prompts, sample workflows, provider and native assets |
| [tests](../../tests/) | Contract, module, integration, compatibility, end-to-end and load tests |
| [evals](../../evals/) | Isolated scenarios, runners and independent scoring |
| [tooling](../../tooling/) | Development commands, builds, packaging, code generation and dependency checks |
| [experiments](../../experiments/) | Standalone design experiments excluded from builds |

### Changing an implementation

- **UI**　Keep [client state](../../packages/client-core/) and [IPC contracts](../../contracts/ipc/) independent of the renderer. Only the trusted host connects directly to the service.
- **Engine**　Keep the [execution cursor](../../core/runtime/src/state.rs) separate from the [host](../../apps/server/src/runtime/). The [kernel](../../core/kernel/native/) controls lifecycle transitions. Exercise obsolete generations, waits, cancellation, unknown effects and checkpoint recovery. Keep evidence tied to current inputs.
- **Language**　Freeze the protocol and behavioral tests first. `npm run check:contracts` compares generated types and JSON Schema. `npm run check:architecture` checks TypeScript imports and declared dependencies in the [Cargo workspace](../../Cargo.toml), including target and build dependencies. `npm run ci:architecture` also checks the frozen service inventory and development entry points. These checks do not audit transitive dependencies outside the workspace.

[Build and debug](../guides/studio-development.md) · [Verification](../verification/README.md) · [Local files](../guides/development-artifacts.md)

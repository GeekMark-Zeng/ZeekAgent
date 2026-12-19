---
status: current
reviewed: 2026-12-19
---

# Repository map

[简体中文](project-structure.zh-CN.md) · [Handbook](../README.md)

Start at the root. The two applications retain separate lockfiles and build environments.

| Path | Owns |
| --- | --- |
| [package.json](../../package.json) · [scripts](../../scripts/) | Root launch commands and Python entry selection |
| [contracts/api](../../contracts/api/) | OpenAPI sources and workspace import/export schema |
| [tooling](../../tooling/) | Build paths and architecture checks |
| [StudioClient/packages/client-core](../../StudioClient/packages/client-core/) | Framework-independent state, cache, stream recovery and pagination |
| [StudioClient/packages/client-sdk](../../StudioClient/packages/client-sdk/) | Request and event interfaces, generated types and validators |
| [StudioClient/packages/design-system](../../StudioClient/packages/design-system/) | Shared visual tokens |
| [evals](../../evals/) | Saturation entry and reproducible meeting-room scenario |
| [StudioClient/src](../../StudioClient/src/) | React views, view state and language resources |
| [StudioClient/desktop](../../StudioClient/desktop/) | Host process, isolated bridge, local service supervision and browser |
| [StudioClient/scripts](../../StudioClient/scripts/) | Packaging, contract generation and documentation checks |
| [CoreService/src](../../CoreService/src/) | Domain models, API, execution modules, built-ins and storage |
| [CoreService/tests](../../CoreService/tests/) · [StudioClient/tests](../../StudioClient/tests/) | Service and desktop regression tests |
| [Docs](../README.md) | Guides, design, reference pages, decisions and validation |
| [Prototypes](../../Prototypes/hyperagent-coordination/README.md) | Standalone design sandbox using sample data |
| `.dev/` | Ignored [local files](../guides/development-artifacts.md) |

To change a capability, start with its public contract and tests. For visible behavior, trace the operation through the desktop bridge to the component. Build scripts depend on the sibling paths of both projects. Keep dependency installs inside their owners.

### Where to replace an implementation

~~~mermaid
flowchart LR
  UI[Studio] --> State[client-core]
  State --> SDK[client-sdk]
  UI --> Bridge[Preload]
  Bridge --> Host[Electron]
  Host --> Runtime[Bundled runtime]
  Host --> API[HTTP / SSE]
  Schema[contracts/api] -.-> SDK
  Schema -.-> API
~~~

- **UI**　Keep the cache and stream recovery in client-core. Inject the request function into CoreApi. Only the trusted desktop host handles network I/O.
- **Runtime**　Start with the [launch adapter](../../StudioClient/desktop/runtime/bundled.ts) and [build script](../../StudioClient/scripts/prepare-sidecar.mjs). Check service ownership, browser, monitoring, SDK and offline maintenance separately. Resolve launch paths only from trusted installed resources.
- **Engine**　Implement the single-step callback in the [run kernel](../../CoreService/src/modules/agent/internal/kernel/). Verify existing checkpoints, cancellation, revised input and unknown effects before replacing the graph implementation.

Run `npm run check:architecture` at the root to compile the client core and SDK separately and check service dependencies and registered transaction access.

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
| [StudioClient/src](../../StudioClient/src/) | React views, local state, languages and generated contract types |
| [StudioClient/desktop](../../StudioClient/desktop/) | Host process, isolated bridge, local service supervision and browser |
| [StudioClient/scripts](../../StudioClient/scripts/) | Packaging, contract generation and documentation checks |
| [CoreService/src](../../CoreService/src/) | Domain models, API, execution modules, built-ins and storage |
| [CoreService/tests](../../CoreService/tests/) · [StudioClient/tests](../../StudioClient/tests/) | Service and desktop regression tests |
| [Docs](../README.md) | Guides, design, interface definitions, decisions and validation |
| [Prototypes](../../Prototypes/hyperagent-coordination/README.md) | Standalone design sandbox using sample data |
| `.dev/` | Ignored [local files](../guides/development-artifacts.md) |

To change a capability, start with its public contract and tests. For visible behavior, trace the operation through the desktop bridge to the component. Build scripts depend on the sibling paths of both projects. Keep dependency installs inside their owners.

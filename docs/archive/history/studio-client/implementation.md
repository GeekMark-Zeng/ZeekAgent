---
status: historical
reviewed: 2026-12-22
---

# Studio integration checks

[简体中文](implementation.zh-CN.md) · [Handbook](../../../README.md)

| Change | Verified behavior |
| --- | --- |
| Root workspace | Studio, desktop, client core and IPC have separate owners. Type checks, sandboxed preload builds, message and browser bridge regressions passed. |
| Six-stage verification | Production Studio opened existing conversations. The packaged desktop started in an isolated profile and shut down its service cleanly after the provenance fix. |
| SDK ownership | Generated bindings and validators live with the transport contract. Screens and the trusted host import the same files. |
| Runtime adapter | The host resolves service, browser, SDK, monitoring and maintenance commands from trusted application resources. |
| Client core | Stream recovery, projections and cache consume injected transport functions. React owns subscriptions only for the mounted view. |
| Contract inputs | Generation and service compatibility checks read the same root contracts. |
| Root entry | A clean isolated development profile opened in Electron. Settings loaded and the service shut down with the window. |
| Reference generation | Both language versions derive operation and field names from the same schema. |
| Documentation isolation | The sealed replay inputs and provider baseline live beside the tests. Deleting retired articles no longer changes those inputs. |
| 2026-12-20 · Verification updates | A single-workspace reply explains the required check state. Tested legacy fallback, source session links, archive visibility, unchanged model request count and API compatibility. |
| 2026-12-20 · File selection | Reproduced a switch to the first file on scope changes. Ran 58 checks covering delivery links, partial lists, missing paths and the diff view. |
| 2026-12-20 · Shutdown order | Observed the same quit event after the desktop host registered. Three runs passed the 500 ms hide check, second-launch guard, service exit and storage flush. |
| 2026-12-22 · Native browser candidate | The existing BrowserHost and WorkerPipe paired with the isolated Rust server and native worker. Windows checks covered touch, refresh, screenshots, isolated storage and loss of the owning test window. A lost receipt stayed unknown. The production launcher is unchanged. |
| 2026-12-22 · Desktop exit observer | A Windows process test caught the watcher retaining the launcher’s output pipe. The native launcher now passes no inherited handles. Normal shutdown and an unexpected exit both wrote the correct PID and exit status, then removed the markers. |

See the [build guide](../../../guides/studio-development.md) and [sample results](../../../verification/results.md).

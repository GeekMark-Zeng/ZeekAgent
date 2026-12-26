---
status: historical
reviewed: 2026-12-26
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
| 2026-12-22 · Native Studio service | The host now resolves all six executables from application resources. Windows checks covered concurrent startup, service ownership, occupied and incompatible profiles, timeout recovery, exit monitor shutdown and stale preconnection rejection. |
| 2026-12-22 · Native providers | Reproduced a schema rejection when saving a Bedrock endpoint without an SDK reference. Checked the reviewed extension against the frozen schema, migrated a versioned provider, inspected all 83 adapters locally and exercised cancellation, identity restrictions and credential ordering. No paid model request was sent. |
| 2026-12-22 · Desktop pairing and exit | An isolated Electron launch paired Studio and BrowserHost with the bundled native service. The dev and debug entry points identified the owned server process. The window hid in 17 ms and the isolated application quit in 97 ms in one local sample. Connection changes invalidated the pending provider draft before any credential write. |
| 2026-12-22 · Windows image | Verified the application archive, all native image hashes, the Electron integrity entry and fuses. A private temporary profile created a workspace through HTTP, closed under the native supervisor and reopened the same identifier through the CLI with only System32 on PATH. |
| 2026-12-22 · Profile handover | Replayed an isolated, generated current-26 profile from a cold copy. Studio opened the same workspace, session and checkpoint IDs through the verified sibling. A replacement executable was blocked during observation and allowed after completion. Tests also covered a held rollback, a missing source, mismatched physical identities and an interrupted publisher. The original database matched its cold copy byte for byte. |
| 2026-12-22 · Read-only history | Studio recognizes a history review before mounting the editor. Two isolated Electron windows opened synthetic current-26 records, including checkpoints, a file diff and an older HyperAgent assignment. All 30 service requests were successful reads. Both candidate directories remained byte-identical. |
| 2026-12-22 · Bundled Node | With an empty tool registry the standalone image ran in isolation and could not read adjacent files. Five Windows checks covered system priority, altered images, hard links and overlapping directories. Offline assembly matched both the image and license digests. |
| 2026-12-22 · Session model preferences | Studio lets a managed follow-up use its staged model unless the user chose one explicitly. Checks of a loopback provider confirmed that reasoning effort stays with the accepted turn across a restart and that resetting an assignment leaves the session default untouched. |
| 2026-12-22 · Saved model names | The composer, HyperAgent and settings match older provider names to current options without rewriting the saved preference. Studio and loopback service checks covered encoded names, nested model IDs and disabled workspace overrides. Ambiguous names stayed unavailable. |
| 2026-12-22 · MCP questions | An approved MCP call can ask the user for structured input. The Studio form presents the actual decision and validates fields before sending. A rendered form test exercised the selection, input and explicit submission. The protected continuation stays with the service. |
| 2026-12-22 · Windows runtime | The dependency check first reproduced a VCRUNTIME140.dll import in all six Rust executables. An explicit x64 release build removed those imports. The broker and browser SDK Node image passed alongside the six programs. The cache and load checks passed 13 cases. |
| 2026-12-22 · Browser preview ownership | Thirty-six focused checks covered connection and storage boundaries. Cancellation, replacement leases and directory junctions left unrelated files intact. The desktop waits for preview cleanup before shutting down. |
| 2026-12-22 · Startup during shutdown | Closing during connection cleanup, service startup or browser pairing could return a stale endpoint. Three IPC cases and five manager checks now reject late delivery and verify cleanup without starting another service. |
| 2026-12-22 · Reopen during exit | Nine lifecycle tests and four windowless Windows Electron runs covered one reopening, two development launchers and failure paths. The paired-launcher fixture simulated exclusive port ownership. It did not open a user window or contact a running development server. |
| 2026-12-22 · Desktop request types | Five regressions showed that string coercion accepted array values for method, mode, browser or window action and diagnostic source. All five are now rejected before dispatch. Named operations and both TypeScript projects passed. |
| 2026-12-26 · Bundled Node in a nested workspace | The embedded loader now participates in the package fingerprint. Six isolated Windows checks covered the pinned image, including its test runner and invalid local manifests. Two checks preserved the installed Node path. |
| 2026-12-26 · Installation and profile safety | Compiled Windows probes checked 12 paths including paired programs, silent dual installs, legacy registrations and competing maintenance. Three desktop tests rejected missing sources and partial installations. No system installation was changed. |
| 2026-12-26 · Desktop inspection receipts | Two offline fixtures skipped file reads and disabled review. Both now read the source, submit the observed quote and check a passing formal verdict before testing change capture or workflow approval. Both TypeScript projects and all five affected cases passed. |
| 2026-12-26 · Workflow language context | The initial offline client suite passed 1,734 checks, skipped 73 conditional cases and found eight tests that still replaced the old preferences API. All eight passed with the design system's language provider and the original English interaction assertions. Studio's default language is unchanged. |
| 2026-12-26 · Native command approvals | Show the same one-time warning, exact arguments, reason and working directory for legacy shell actions and native command receipts. Covered by 10 conversation action tests and both TypeScript checks. |
| 2026-12-26 · Activity navigation | The inspector owns item selection so moving between task details and the list leaves the rest of the conversation mounted. A new destination supersedes local selection. Type checks and 100 activity, message and coordination cases passed. |
| 2026-12-22 · Tool execution history | Native calls now show their recorded outcome, including older receipts with only a failure flag. A browser explanation requires a native receipt bound to that operation. Verified 70 client cases. |
| 2026-12-22 · Azure CLI identity | Both Azure integrations distinguish protocol availability from identity support. Studio shows a saved CLI identity read-only, explains the disabled option and blocks submission. Isolated tests confirmed no other identity was selected and no credentials were written. No live CLI was used. |
| 2026-12-22 · Coordinator provider identity | The model menu asks for a fresh choice if the saved provider was replaced. A name match cannot select the replacement. Three Studio checks covered normal reselection, a stale alias and an explicit patch with the current revision. |

See the [build guide](../../../guides/studio-development.md) and [sample results](../../../verification/results.md).

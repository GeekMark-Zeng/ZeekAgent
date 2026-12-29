---
status: historical
reviewed: 2026-12-30
---

# Studio integration checks

[简体中文](implementation.zh-CN.md) · [Handbook](../../../README.md)

These 69 historical Studio observations are grouped by feature. Dates, samples, counts and limitations refer to the builds reviewed at the time. For current behavior, use the [Studio guide](../../../guides/studio-client.md) and [compatibility matrix](../../../verification/rust-port.md).

[Sessions and checkpoints](#sessions-and-checkpoints) · [Dispatch and reports](#dispatch-and-reports) · [Models and extensions](#models-and-extensions) · [Profiles and recovery](#profiles-and-recovery) · [Browser and permissions](#browser-and-permissions) · [Startup and shutdown](#startup-and-shutdown) · [Client and contracts](#client-and-contracts)

## Sessions and checkpoints

| Change | Verified behavior |
| --- | --- |
| 2026-12-30 · Markdown drafts | Previewed a workspace message and a HyperAgent message in Windows Studio with an isolated service and a local test model. The preview made no model requests. Each message was stored once. Formatting and Windows paths survived reload. Regression checks covered copying without sending, inert links, literal HTML, unknown syntax labels, whitespace and verbatim dispatch excerpts. |
| 2026-12-30 · Checkpoint explanations | A blocked item displayed a positive observation in place of the reason. The checkpoint view now requests the saved verifier explanations separately and keeps the original evidence intact. The legacy response shape remains the default. |
| 2026-12-29 · Goal in the workspace composer | Reproduced the missing option. Selecting Goal on a new draft preserves the message, makes one Standard request with Goal review and sends no control turn. Active work keeps its own policy. Both affected files passed 15 client tests. |
| 2026-12-28 · Checkpoint freshness | The timeline showed only five of eighteen checkpoints after switching away during execution. The last viewer now releases the list. Returning requests one fresh list. Finish and recovery events refresh the owning session only. Three regression cases failed before the fix. All 79 focused tests passed afterward. |
| 2026-12-28 · Recovery and evidence | In the final Windows client, the saved Goal answer and the matching checkpoint showed the same single gap among 19 requirements. All 27 checkpoints remained visible. Sol had one progress update and one linked blocker. Both directions of navigation worked, all nine checkpoints remained visible and resume stayed disabled. Reopening the records added no model calls. |
| 2026-12-27 · Edited files | In Studio the original message and change tree both showed +1 and −0 for the saved note. The separate replay had no edits. A three-line test fixture kept its original counts in four API views after a manual edit and service restart. |
| 2026-12-27 · Checkpoint replay | Fixed a stale conversation after a fast replay and removed the inapplicable resume input from its confirmation. In the packaged desktop, a paused 12-checkpoint run continued after restart with the same five tool attempts. Replaying step 2 created a second run. Both replies and all 17 checkpoints appeared without refresh. File contents and modification time were unchanged. 110 focused tests and both type checks passed. |
| Recovery and messages | Reviewed a recovery preview with four changed paths and 21 operations. Recovery messages, tool types and provider refusal categories use localized text. The UI retains external source highlighting while its examples use native project files. |
| 2026-12-20 · File selection | Reproduced a switch to the first file on scope changes. Ran 58 checks covering delivery links, partial lists, missing paths and the diff view. |
| 2026-12-26 · History navigation on Windows | A read-only Studio window opened the reviewed ZeekTest workspace, the 1219e conversation, its seven-entry checkpoint timeline, file diffs and the linked HyperAgent work item. Eight UI tests and both type checks passed after hiding the generated provider ID behind a tooltip. |
| 2026-12-22 · Tool execution history | Native calls now show their recorded outcome, including older receipts with only a failure flag. A browser explanation requires a native receipt bound to that operation. Verified 70 client cases. |
| 2026-12-26 · Workspace replies | In an isolated Edge component replay at 802 and 372 px, the text-to-status gap fell from 52 to 10 px and from 57 to 15 px. Hover caused no layout shift. The 1226b reply retained its four files and displayed 9/14 with the evidence gaps in place of a runtime alert. No acceptance or retry was issued. 189 targeted UI tests and 11 native checks passed. |
| 2026-12-27 · Self-directed workspace replies | Goal selects Standard only for a new draft. The conversation shows the authorized reply excerpt and source link. An execution-only completion has no outstanding formal checklist. The eight affected UI groups passed 165 tests including the live layout case. |

## Dispatch and reports

| Change | Verified behavior |
| --- | --- |
| 2026-12-28 · Work item details | Six [two-window runs](../../../verification/stability.md) checked 144 activations. Each fetched the selected task once. Closing the last view releases the cached detail. A mismatched objective cannot expose instructions or actions. The median expansion P95 was 61.75 ms on the 32 Hz desktop and still exceeded 60 ms. |
| 2026-12-27 · Report previews | Two production notices ended at 180 characters within a filename or sentence. Studio now uses complete sentences or indicates omitted text while retaining failures. All 70 conversation panel tests and both type checks passed. In Windows Studio the Sol record showed four distinct updates and both links led back to the exact request. |
| 2026-12-20 · Verification updates | A single-workspace reply explains the required check state. Tested legacy fallback, source session links, archive visibility, unchanged model request count and API compatibility. |
| 2026-12-26 · Windows sender and result navigation | In the isolated build with manifest `67dd6b8d719c`, the workspace sender opened the 1226a request. The blocked reply returned to the original session. All 38 checkpoints were available, and the the CLI entry diff opened at step 37. Normal shutdown preserved the source digests and call counts. |
| 2026-12-26 · Source attribution after restart | Match native user messages to a recorded dispatch by session, message, version, digest and original input. Leave content unchanged. Three service checks, 77 client tests and desktop and renderer type checks passed. |
| 2026-12-26 · One explanation per failed work item | The client distinguishes missing evidence from product failures and keeps the link. It retains conflicting results. The workspace also localizes five native review reasons. 73 conversation tests and both TypeScript checks passed. |
| 2026-12-26 · Final packaged checks | On the same read-only archive, Studio followed a coordinator link into sundial-1220c and back. It displayed seven checkpoints, 11 passed and eight blocked, and the matching file diff. Nine live host checks passed after prebuilding the runtime. At 32 Hz the mixed two-window test measured 61.7 ms for expansion and 61.8 ms for details at P95. Expansion missed the 60 ms gate. |
| 2026-12-26 · Desktop inspection receipts | Two offline fixtures skipped file reads and disabled review. Both now read the source, submit the observed quote and check a passing formal verdict before testing change capture or workflow approval. Both TypeScript projects and all five affected cases passed. |
| 2026-12-26 · Activity navigation | The inspector owns item selection so moving between task details and the list leaves the rest of the conversation mounted. A new destination supersedes local selection. Type checks and 100 activity, message and coordination cases passed. |
| 2026-12-27 · Read markers | Matched native notification IDs to visible message anchors without changing the stored identity. After the fix, 88 client checks passed. Reopening the packaged client cleared the visible result only, left two unopened conversations unread and preserved the reply link, changes and 23 checkpoints. |
| 2026-12-27 · Workspace reports in chat | A progress update, a pending decision and a result each keep their own message. A preview of the same report does not add another bubble. Older quotes and unread markers navigate to the stored notice, including notices on earlier pages. Verified 107 focused UI checks and TypeScript compilation. Two desktop-only checks were excluded. |
| 2026-12-27 · Reminder preferences | Hiding progress keeps the original unread records and lets earlier questions surface. Reading a later result does not consume hidden progress. Restoring the setting brings unread progress back. Muting stage badges affects only the navigation icon. Verified nine storage tests, 39 client checks and TypeScript compilation, including cross-window updates. One live-only check was excluded. |

## Models and extensions

| Change | Verified behavior |
| --- | --- |
| Workspace model selection | Selecting a model in Settings stays in the owning window. The saved override was confirmed for a single test workspace while the global default remained unset. |
| Model selection | A separate popup could lose the click during activation. Session and coordinator model search now use the same window as the message editor. Verified the selected model in Studio and in the saved session. |
| Model defaults | Discovery and manual entry share provider-scoped defaults. Tests covered explicit restrictions across integrations, incomplete metadata, private aliases, late discovery results and restoring overrides. Local cache replay needed no edits for 46 general GPT models. |
| 2026-12-22 · Native providers | Reproduced a schema rejection when saving a Bedrock endpoint without an SDK reference. Checked the reviewed extension against the frozen schema, migrated a versioned provider, inspected all 83 adapters locally and exercised cancellation, identity restrictions and credential ordering. No paid model request was sent. |
| 2026-12-22 · Session model preferences | Studio lets a managed follow-up use its staged model unless the user chose one explicitly. Checks of a loopback provider confirmed that reasoning effort stays with the accepted turn across a restart and that resetting an assignment leaves the session default untouched. |
| 2026-12-22 · Saved model names | The composer, HyperAgent and settings match older provider names to current options without rewriting the saved preference. Studio and loopback service checks covered encoded names, nested model IDs and disabled workspace overrides. Ambiguous names stayed unavailable. |
| 2026-12-22 · MCP questions | An approved MCP call can ask the user for structured input. The Studio form presents the actual decision and validates fields before sending. A rendered form test exercised the selection, input and explicit submission. The protected continuation stays with the service. |
| 2026-12-26 · Workflow language context | The initial offline client suite passed 1,734 checks, skipped 73 conditional cases and found eight tests that still replaced the old preferences API. All eight passed with the design system's language provider and the original English interaction assertions. Studio's default language is unchanged. |
| 2026-12-22 · Azure CLI identity | Both Azure integrations distinguish protocol availability from identity support. Studio shows a saved CLI identity read-only, explains the disabled option and blocks submission. Isolated tests confirmed no other identity was selected and no credentials were written. No live CLI was used. |
| 2026-12-22 · Coordinator provider identity | The model menu asks for a fresh choice if the saved provider was replaced. A name match cannot select the replacement. Three Studio checks covered normal reselection, a stale alias and an explicit patch with the current revision. |

## Profiles and recovery

| Change | Verified behavior |
| --- | --- |
| Native package and history | The packaged server matched the frozen 243-operation inventory. Two synthetic profiles served 13 and 18 read-only requests with unchanged contents. The real desktop showed 23 checkpoints on a paused run and four paths with 21 operations in a completed run's preview. No paid replay was confirmed. |
| Packaged maintenance | The unpacked Windows app selected the isolated installed profile and preserved it on cancellation. Packaging checks matched the helper digest to the desktop host and verified static MSVC linkage. |
| Factory reset on Windows | The isolated production renderer handed off to the native review before the last window was destroyed. Cancellation kept the project registration. A confirmed reset removed one registration and one managed backup. Both the external README and manual export retained their hashes. Reopening the same profile created an empty database with clean integrity and foreign key checks. Separate regressions cover WAL preview, migration refusal and a session-only Windows vault entry. No daily or migrated production database was erased. |
| 2026-12-22 · Profile handover | Replayed an isolated, generated current-26 profile from a cold copy. Studio opened the same workspace, session and checkpoint IDs through the verified sibling. A replacement executable was blocked during observation and allowed after completion. Tests also covered a held rollback, a missing source, mismatched physical identities and an interrupted publisher. The original database matched its cold copy byte for byte. |
| 2026-12-22 · Read-only history | Studio recognizes a history review before mounting the editor. Two isolated Electron windows opened synthetic current-26 records, including checkpoints, a file diff and an older HyperAgent assignment. All 30 service requests were successful reads. Both candidate directories remained byte-identical. |
| 2026-12-26 · Profile selection and review metadata | Ten boundary cases and 19 read-only history checks covered nested database paths, empty profiles, saved permission and execution mode, and the coordinator choice without model resolution. The desktop and client TypeScript checks passed. Two offscreen Electron scenarios returned 13 and 18 successful read-only responses with unchanged profile digests. The localized status passed the 18-request scenario again at narrow width. |
| 2026-12-26 · Installation and profile safety | Compiled Windows probes checked 12 paths including paired programs, silent dual installs, legacy registrations and competing maintenance. Three desktop tests rejected missing sources and partial installations. No system installation was changed. |
| 2026-12-27 · Built-in connection | Distinguished legacy data from paired and unidentified database failures. Exposed the client diagnostic log and clarified the help command. Verified 37 client tests, type checking and the Chinese dialog on an isolated legacy profile. |

## Browser and permissions

| Change | Verified behavior |
| --- | --- |
| 2026-12-22 · Native browser candidate | The existing BrowserHost and WorkerPipe paired with the isolated Rust server and native worker. Windows checks covered touch, refresh, screenshots, isolated storage and loss of the owning test window. A lost receipt stayed unknown. The production launcher is unchanged. |
| 2026-12-22 · Desktop pairing and exit | An isolated Electron launch paired Studio and BrowserHost with the bundled native service. The dev and debug entry points identified the owned server process. The window hid in 17 ms and the isolated application quit in 97 ms in one local sample. Connection changes invalidated the pending provider draft before any credential write. |
| 2026-12-22 · Bundled Node | With an empty tool registry the standalone image ran in isolation and could not read adjacent files. Five Windows checks covered system priority, altered images, hard links and overlapping directories. Offline assembly matched both the image and license digests. |
| 2026-12-22 · Browser preview ownership | Thirty-six focused checks covered connection and storage boundaries. Cancellation, replacement leases and directory junctions left unrelated files intact. The desktop waits for preview cleanup before shutting down. |
| 2026-12-26 · Bundled Node in a nested workspace | The embedded loader now participates in the package fingerprint. Six isolated Windows checks covered the pinned image, including its test runner and invalid local manifests. Two checks preserved the installed Node path. |
| 2026-12-26 · Native command approvals | Show the same one-time warning, exact arguments, reason and working directory for legacy shell actions and native command receipts. Covered by 10 conversation action tests and both TypeScript checks. |

## Startup and shutdown

| Change | Verified behavior |
| --- | --- |
| 2026-12-27 · Dynamic endpoints | A loopback request failed with `bad port`. The HTTP preview reproducer selected a blocked port, then issued a single POST on an allowed address after the fix. Exhausting the candidates closed every socket. Browser lease checks and timeouts were unchanged. |
| Six-stage verification | Production Studio opened existing conversations. The packaged desktop started in an isolated profile and shut down its service cleanly after the provenance fix. |
| Root entry | A clean isolated development profile opened in Electron. Settings loaded and the service shut down with the window. |
| 2026-12-20 · Shutdown order | Observed the same quit event after the desktop host registered. Three runs passed the 500 ms hide check, second-launch guard, service exit and storage flush. |
| 2026-12-22 · Desktop exit observer | A Windows process test caught the watcher retaining the launcher’s output pipe. The native launcher now passes no inherited handles. Normal shutdown and an unexpected exit both wrote the correct PID and exit status, then removed the markers. |
| 2026-12-22 · Native Studio service | The host now resolves all six executables from application resources. Windows checks covered concurrent startup, service ownership, occupied and incompatible profiles, timeout recovery, exit monitor shutdown and stale preconnection rejection. |
| 2026-12-22 · Windows image | Verified the application archive, all native image hashes, the Electron integrity entry and fuses. A private temporary profile created a workspace through HTTP, closed under the native supervisor and reopened the same identifier through the CLI with only System32 on PATH. |
| 2026-12-22 · Windows runtime | The dependency check first reproduced a VCRUNTIME140.dll import in all six Rust executables. An explicit x64 release build removed those imports. The broker and browser SDK Node image passed alongside the six programs. The cache and load checks passed 13 cases. |
| 2026-12-22 · Startup during shutdown | Closing during connection cleanup, service startup or browser pairing could return a stale endpoint. Three IPC cases and five manager checks now reject late delivery and verify cleanup without starting another service. |
| 2026-12-22 · Reopen during exit | Nine lifecycle tests and four windowless Windows Electron runs covered one reopening, two development launchers and failure paths. The paired-launcher fixture simulated exclusive port ownership. It did not open a user window or contact a running development server. |
| 2026-12-27 · Request diagnostics | Failure events identify an operation from the public contract without recording request arguments or session IDs. All 41 desktop boundary tests passed. In Studio an optional title job returned 404 while the original conversation and checkpoints remained available. |

## Client and contracts

| Change | Verified behavior |
| --- | --- |
| 2026-12-30 · Appearance | Checked six palettes in light and dark mode in an isolated Windows build. The editor matched the palette samples and both choices survived reload. English and Chinese controls fit ten window widths at 14 and 24 px after shortening a clipped code sample. Menu synchronization and read-only history settings passed targeted tests. |
| Root workspace | Studio, desktop, client core and IPC have separate owners. Type checks, sandboxed preload builds, message and browser bridge regressions passed. |
| SDK ownership | Generated bindings and validators live with the transport contract. Screens and the trusted host import the same files. |
| Runtime adapter | The host resolves service, browser, SDK, monitoring and maintenance commands from trusted application resources. |
| Client core | Stream recovery, projections and cache consume injected transport functions. React owns subscriptions only for the mounted view. |
| Contract inputs | Generation and service compatibility checks read the same root contracts. |
| Reference generation | Both language versions derive operation and field names from the same schema. |
| Documentation isolation | The sealed replay inputs and provider baseline live beside the tests. Deleting retired articles no longer changes those inputs. |
| 2026-12-22 · Desktop request types | Five regressions showed that string coercion accepted array values for method, mode, browser or window action and diagnostic source. All five are now rejected before dispatch. Named operations and both TypeScript projects passed. |

See the [build guide](../../../guides/studio-development.md) and [sample results](../../../verification/results.md).

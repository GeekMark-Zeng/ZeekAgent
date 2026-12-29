---
status: current
reviewed: 2026-12-29
---

# Tool access and isolation

[简体中文](tools.zh-CN.md) · [Handbook](../README.md)

[Tool discovery](model-input.md) · [Before granting access](#before-granting-access) · [Command inputs](#choosing-command-inputs) · [Browser checks](#browser-checks)

A visible tool is a possible action. Each call still passes authorization and live scope checks. When reviewing a request, check the workspace, command, declared input and output paths, network destination and expected effects.

| Action | Boundary | Evidence to inspect |
| --- | --- | --- |
| Read or edit | Granted paths and file version | Relative path, previous digest and change |
| Validate | Immutable inputs, private scratch and supported execution backend | Command, execution owner, environment, exit status and output |
| Workspace command | Declared effects and applicable approvals | Operation receipt and resulting files |
| Browser | Assigned host, isolated profile, allowed navigation and inputs | Viewport, actions, assertions and captured result |
| Delegate | Task scope, workspace and authorized input | Assignment and the recipient's own receipts |

## Why workspace access can still reject a write

Check the registered root, target file and operation first. The model proposes an action. The host checks each constraint, including for approved commands.

[Task scope](../../apps/server/src/tasks/scope.rs) receives only pending user passages and the active limits. A proposal to change them must cite the actual instruction. The host applies the decision at its original revision. A rejected model request, a malformed response and a locally denied proposal lead to distinct failure categories on the scope check. The record carries no model arguments or source text. A failed check still blocks writes. A missing `write_scope` field fails validation even when the correct value would have been an explicit `null`.

| Requested boundary | Effective rule |
| --- | --- |
| Create within this workspace | A sole subtree selector `.` limits operations on already admitted descendants. It cannot address the directory itself. |
| Only change `docs/` | Only matching descendants are candidates. Combining the root selector with a narrower allowance is invalid. |
| Exclude a path or keep a file under another agent's control | Denials, file ownership and every inherited layer still apply. A recursive removal cannot erase a protected child. |

### Interpreting a scope question

A workspace selector is a restriction on operations, never a filesystem address. It needs a single current input with a verifiable opening directive. An omitted narrower folder, a conflicting prohibition or an uncertain proposal keeps writes on hold. Workflow definitions and historical imports still require ordinary path rules. See the [scope cases](../../tests/compatibility/coordination/routing.test.mjs).

For Chinese instructions, the service checks each clause for the subject of a restriction. A dependency constraint or a limit on successful operations can describe the product. An explicit file, directory, operation or path restriction still takes precedence over a workspace marker. A rejected proposal carries a diagnostic category such as an unmatched quotation or an unverified workspace selector, without the underlying text.

A managed task can be blocked on a current scope question with no files, changes or submitted acceptance items. If execution evidence is required, the service preserves that blocked decision without starting reviewers on an empty workspace. Existing files, submitted evidence and interactive questions follow the normal review and recovery paths.

Answer a scope question with a specific limit or an explicit release such as “Lift the file restriction.” Only evidence from a new user message after the question can resolve it. “Continue” leaves the limit in place. Invalid layer numbers require clarification. An actual revision conflict invalidates the decision.

The [task policy](../../core/delegation/native/src/scope.rs) and the [file guard](../../core/security/native/src/scope.rs) enforce these restrictions together. A selector cannot turn read-only access into write access.

## Editing a file again

The agent receives the path and revision after a workspace edit. Studio retains the before and after images for changes and recovery. The tool response omits their private handles. To inspect the current file, read its authorized path.

In Sim, a local argument error before dispatch leaves a visible `revision_ref` usable for that same file. A failed edit after dispatch invalidates it. Every write still checks the full digest against the current file.

## Reading a command preview

The [preview formatter](../../core/context/native/src/receipt.rs) omits internal snapshots and process launch references from repeated model input. The [acceptance resolver](../../adapters/storage/native/src/verification/resolve.rs) reads the original execution record, streams and digests.

| Situation | Model action |
| --- | --- |
| A failure appears at the end of a large log | Check the head and tail. Standard output and error each use `tool_preview_chars`, defaulting to 2,000 characters |
| The middle is missing | Check the preview flag and page through the permitted artifact using byte offsets |
| The actor cannot retrieve the stream | Keep the existing visible preview. An ID grants no additional access. Stream termination and preview clipping have separate flags |

Sim's `read` takes exactly one selector. Use `directory` with optional `limit`, or `path` with line or byte parameters. Load `read_artifact` before reading an artifact. The [alias definition](../../core/tools/src/compact.rs) follows the available branches. Execution validates the selected operation again.

## Choosing command inputs

A validation needs a closed set of `input_paths`. Declare only the source files, fixtures and tests the command needs. A literal `["."]` explicitly selects the available tree. Omitting the field cannot silently widen access. Workspace commands keep their own permission and write checks.

Use `input_paths: []` to inspect the runtime without exposing project files. With no project subdirectory, a bare `--version` or Node `-v` also binds to an empty list. The service runs the program in an empty read-only directory and retains program, authorization, isolation and timeout checks. The process cannot establish product evidence. Browser validation and explicit remeasurement still require real inputs.

| Execution path | Program selection | Files and network |
| --- | --- | --- |
| Local validation | A registered program and an argument array. No literal shell. | Frozen inputs and private scratch space. |
| Windows workspace | A registered program, or an authorized Standard-mode script using an offered shell. | Current workspace policy. Explicit approval for host effects is separate. |
| Linux container | An executable installed in the selected image. Standard can also use `sh` or `bash`. | Disposable snapshot, guarded publication and an approved list of network destinations. |

Direct local execution does not search the ambient `PATH`. A tool such as Cargo or Go installed in a container is available only in that environment. A container command needs a main task with workspace write access. It cannot serve as an independent read-only check or replace an unavailable local validator.

Windows keeps its system PowerShell and cmd choices. An explicitly selected `shell=pwsh` uses [PowerShell 7](../../adapters/sandbox/native/src/windows/pwsh.rs) only when the verified installation and the current isolated operation permit it. It cannot be selected as a validation program, a Sim script, a restored approval or a fallback to host execution. Local Git Bash and sh are not offered. Their runtime could not start under the tested Windows isolation policy.

## Before granting access

- Check the effective user, project and agent settings. A later restriction can narrow existing access. A subtask cannot acquire a sibling project's files merely by naming them.
- A host command or MCP server can reach resources outside a workspace. Inspect the executable and destination. Reject unexpected requests.
- When native isolation is unavailable, inspect the blocker. Do not retry an isolated check as unrestricted host execution.
- If a write may have succeeded before disconnect, verify the target and recorded result before deciding to repeat it.

## When a tool asks another question

Connecting an MCP server and running a tool are separate decisions. Check the tool name, destination and inputs. A follow-up answer is bound to this connection, negotiated protocol, catalog and request. A restart can reopen an unanswered question. If a send was interrupted, check its result before continuing. A session without a workspace can use an approved remote connection but cannot start a local stdio server.

## Browser checks

| Engine | Choose it for |
| --- | --- |
| Chromium | Default desktop execution, including native touch, downloads, uploads, storage fault injection and authorized local services. |
| WebKit | Explicit `engine=webkit` with `entry_mode=preview` in a paired Studio. Check static pages, interactions and screenshots. |

[Scenario admission](../../adapters/browser/native/src/scenario.rs) rejects unsupported combinations before launch. WebKit runs in a dedicated Windows sandbox with individually verified runtime files. Page resources come from the authorized frozen inputs. [Evidence validation](../../core/verification/native/src/browser.rs) checks the actual engine and grant. A passing receipt from a different engine cannot satisfy the request.

Use visible labels or accessible names. Compare scrollable width with the actual viewport. [Assigned interaction checks](../../core/verification/native/src/requirements/rendered.rs) preserve the requested input method and screen size.

| Requested result | Evidence on the assigned viewport |
| --- | --- |
| Desktop and narrow screens | Use `browser_resize` before testing each width. Desktop starts at 768 CSS px. Narrow ends at 480 CSS px. |
| Keyboard | Press the key or key sequence and assert the resulting state before any other interaction. A mouse click cannot substitute. |
| Touch | Use a native tap with a trusted touch receipt and an assertion on the visible result. A narrow window alone does not imply a touchscreen requirement. |
| Restore a corrupt save | Download a populated backup, damage the stored state, reload and verify protection. Import the original download, verify restoration and check it again after reopening. Keep a viewport-specific sequence together. |

Different requirements can target different devices. Desktop keyboard control and phone touch control need two corresponding demonstrations. A shared requirement for both views needs evidence in both. A rejected invalid import alone does not demonstrate recovery from a damaged save.

Only a successful screenshot step can automatically provide an authorized image to a vision model. A downloaded image requires an explicit artifact read, which rechecks the session, visibility and source. Text-only models retain the reference. A screenshot alone cannot stand in for the recorded action.

[Review results](verification.md) · [Workspace changes](../guides/review.md)

[Register a tool and validate its arguments](../implementation/core-service/tool-contracts.md)

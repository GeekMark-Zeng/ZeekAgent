---
status: current
reviewed: 2026-12-27
---

# Tool access and isolation

[简体中文](tools.zh-CN.md) · [Handbook](../README.md)

A visible tool is a possible action. Each call still passes authorization and live scope checks. When reviewing a request, check the workspace, command, declared input and output paths, network destination and expected effects.

| Action | Boundary | Evidence to inspect |
| --- | --- | --- |
| Read or edit | Granted paths and file version | Relative path, previous digest and change |
| Validate | Immutable inputs, private scratch and supported execution backend | Command, execution owner, environment, exit status and output |
| Workspace command | Declared effects and applicable approvals | Operation receipt and resulting files |
| Browser | Assigned host, isolated profile, allowed navigation and inputs | Viewport, actions, assertions and captured result |
| Delegate | Task scope, workspace and authorized input | Assignment and the recipient's own receipts |

### Choosing command inputs

A validation needs a closed set of `input_paths`. Declare only the source files, fixtures and tests the command needs. A literal `["."]` explicitly selects the available tree. Omitting the field cannot silently widen access. Workspace commands keep their own permission and write checks.

### Before granting access

- Check the effective user, project and agent settings. A later restriction can narrow existing access. A subtask cannot acquire a sibling project's files merely by naming them.
- A host command or MCP server can reach resources outside a workspace. Inspect the executable and destination. Reject unexpected requests.
- When native isolation is unavailable, inspect the blocker. Do not retry an isolated check as unrestricted host execution.
- If a write may have succeeded before disconnect, verify the target and recorded result before deciding to repeat it.

### When a tool asks another question

Connecting an MCP server and running a tool are separate decisions. Check the tool name, destination and inputs. A follow-up answer is bound to this connection, negotiated protocol, catalog and request. A restart can reopen an unanswered question. If a send was interrupted, check its result before continuing. A session without a workspace can use an approved remote connection but cannot start a local stdio server.

### Browser checks

Use visible labels or accessible names. For a mobile interaction, require a recorded touch action and its resulting state. Compare scrollable width with the actual viewport. Verify recovery after reload against the expected state. Supported vision models can see the authorized screenshot. A read of an image artifact rechecks the session, visibility and source. Text-only models retain the reference. A screenshot alone cannot stand in for the recorded action.

[Review results](verification.md) · [Workspace changes](../guides/review.md)

[Register a tool and validate its arguments](../implementation/core-service/tool-contracts.md)

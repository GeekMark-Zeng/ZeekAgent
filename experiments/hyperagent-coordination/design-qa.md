# Check the interaction demo

[简体中文](design-qa.zh-CN.md)

[Demo](README.md) · [Example conversations](content.md)

Use the local payment example for these checks. The images record the demo layout. Consult current Studio for production icons, task controls and permissions.

| Reference view | Action | Expected observation |
| --- | --- | --- |
| [Desktop](media/desktop.jpg) | Expand the completed group, select the order service, then address the gateway | Ten work orders appear. Only the gateway gets the follow-up, regardless of which row is open |
| [Narrow window](media/narrow-status.jpg) | Use a viewport at or below 760 px and open and close workspace status | Status opens in a drawer. Focus returns to the opening button and the conversation stays intact |
| [Model menu](media/model-menu.jpg) | Search for `deepseek`. Dismiss with Esc, then reopen and select with Enter | Esc restores trigger focus. The selected model leaves previous message labels unchanged |
| [Clarification](media/clarification.jpg) | Send an ambiguous payment request and then an exact alias | No dispatch before clarification. One workspace then receives the original instruction once |

## How to verify

- [Routing tests](tests/coordination.test.mjs) check ownership, dependencies, queuing and clarification.
- [Session tests](tests/session-ui.test.mjs) check focus, menus, copy, draft height and history navigation. Both sets run with `npm test`.
- For actual approvals, workspace isolation and recovery use the [production checks](../../docs/verification/README.md). This standalone demo has no such service effects.

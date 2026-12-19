# HyperAgent interaction prototype

[简体中文](README.zh-CN.md)

[Return to ZeekAgent](../../README.md) · [Production guide](../../Docs/guides/hyperagent.md)

This independent Vite app uses local examples. The left panel chats with HyperAgent and the right panel shows workspace status. Selecting a status row does not retarget the composer.

Try asking the gateway to check callbacks. Change the coordinator model, then inspect the workspace task's own model. Try an ambiguous workspace name and check the clarification. Local interactions do not authorize work in the desktop application.

| Inside this directory | Result |
| --- | --- |
| `npm ci` and `npm run dev` | Install locked dependencies and open the local preview |
| `npm test` | Run routing and session tests |
| `npm run build` and `npm run test:sites` | Build and check the independent demo |

The demo uses [Lucide Tower Control](https://github.com/lucide-icons/lucide/blob/0.468.0/icons/tower-control.svg). The production client uses its own current branding.

[Example conversations](content.md) · [Interaction checks](design-qa.md)

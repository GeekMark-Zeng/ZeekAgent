# HyperAgent interaction prototype

[简体中文](README.zh-CN.md)

[Return to ZeekAgent](../../README.md) · [Production guide](../../docs/guides/hyperagent.md)

Explore cross-project work in a standalone Vite prototype. It uses fictional payment projects, local routing rules and simulated receipts. Interactions stay in the demo, without connecting to CoreService, changing real project permissions or contacting providers.

![Coordination chat on the left and workspace status on the right](media/desktop.jpg)

## Try the payment example

1. Open the payment release example. It has ten work orders with the completed group initially collapsed. Expand a row to inspect its instructions and execution settings.
2. Leave the row open and send “Ask api-gateway to check callbacks” in the main conversation. Check that only `api-gateway` receives the follow-up. Selecting a status row leaves the composer addressed to HyperAgent.
3. Try [ambiguous recipients and model selection](content.md). In a narrow window, open the status drawer and close it to return to the conversation.

## What the prototype shows

| Observe in this demo | Verify in Studio |
| --- | --- |
| Current coordination objective, assigned work and model choices | Live model routes, authorization, credentials and usage |
| Queue groups and waiting states after advancing a step | Shared capacity, service restarts and checkpoint recovery |
| Recipient clarification and simulated replies | Actual workspace operations, tool execution and formal review |

The [local catalog](src/catalog.zh-CN.json) holds routing vocabulary, labels and project fixtures. The [prototype loader](src/content.js) and tests share it. Editing a guide leaves recognized names and model bindings unchanged.

## Maintenance checks

| Inside this directory | Result |
| --- | --- |
| `npm ci` and `npm run dev` | Install locked dependencies and open the local preview |
| `npm test` | Run routing and session tests |
| `npm run build` and `npm run test:sites` | Build and check the independent demo |

The demo uses [Lucide Tower Control](https://github.com/lucide-icons/lucide/blob/0.468.0/icons/tower-control.svg). The production client uses its own current branding.

[Example conversations](content.md) · [Interaction checks](design-qa.md)

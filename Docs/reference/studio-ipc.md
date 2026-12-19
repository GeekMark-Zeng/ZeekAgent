---
status: current
reviewed: 2026-12-19
---

# Desktop bridge

[简体中文](studio-ipc.zh-CN.md) · [Handbook](../README.md)

| Layer | Responsibility |
| --- | --- |
| [Renderer](../../StudioClient/src/) | Render state, request named operations and display user choices |
| [Sandboxed bridge](../../StudioClient/desktop/) | Expose a narrow set of typed actions across process boundaries |
| [Host](../../StudioClient/desktop/main/) | Manage the service, HTTP, event streams, files and window lifecycle |
| [Contracts](../../StudioClient/packages/client-sdk/generated/) | Specify operation IDs, parameters and result shapes |

### Add an operation

1. Update the [machine contract](api/openapi/README.md) before regenerating bindings.
2. Validate operation, arguments, payload size and sender in the host. Keep raw network and filesystem access out of the renderer.
3. Route progress through the existing event stream. Cancel obsolete subscriptions on navigation. Reject stale replies after a scope or connection change.
4. Exercise cancellation, reconnection, permission denial and malformed responses. Preserve the sandbox, content security policy and separate browser profiles.

---
status: current
reviewed: 2026-12-29
---

# Desktop bridge

[简体中文](studio-ipc.zh-CN.md) · [Handbook](../README.md)

| Layer | Responsibility |
| --- | --- |
| [Renderer](../../apps/studio/src/) | Render state, request named operations and display user choices |
| [Sandboxed bridge](../../apps/desktop/) | Expose a narrow set of typed actions across process boundaries |
| [Host](../../apps/desktop/main/) | Manage the service, HTTP, event streams, files and window lifecycle |
| [Contracts](../../packages/client-sdk/generated/) | Specify operation IDs, parameters and result shapes |

## Trace a Context panel call

1. The [panel](../../apps/studio/src/features/conversation/ContextPanel.tsx) requests window estimates and observed sources using the same `session_id`. It displays them together only when session, version and context epoch match.
2. The [preload](../../apps/desktop/preload/index.ts) exposes contracted actions. The [host](../../apps/desktop/ipc/host.ts) checks the [arguments](../../apps/desktop/ipc/validation.ts). The page cannot select an arbitrary executable or filesystem operation.
3. **Preview compression** uses the observed context revision and ETag. Preview and apply are separate requests. If the user switches sessions during the request, the old response must not overwrite the new sources.
4. After commit, the [event stream](api/api-events.md) updates the view. Switching profiles or services requires reading the new state.

## Service ownership

Studio starts the native supervisor from the installed `core-runtime` directory. The supervisor pins the service executable and the data directory. Each launch has a new nonce and a private browser pairing secret sent on stdin. The host accepts a matching child PID, nonce and numeric loopback endpoint. The optional `paired_profile` flag confirms that the server admitted the designated native sibling during [offline conversion](../guides/recovery.md). It can never supply an executable or a directory path.

| Event | Host behavior |
| --- | --- |
| Concurrent attachment | Share the pending startup and reject a stale endpoint after shutdown |
| Profile occupied | Leave the other service running and report the conflict |
| Unknown or incompatible profile | Preserve the data. Offer the offline tool's help in the connection dialog |
| Desktop exit or owner pipe closed | Stop the owned service and its descendants. An external service remains independent |

Local adapter inspection runs `zeekagent.exe provider-runtime` from the verified bundle. It accepts a catalog integration identifier. No provider secret or model request is needed. The renderer cannot install a runtime, choose a program or pass arbitrary arguments.

## Add an operation

1. Update the [machine contract](api/openapi/README.md) before regenerating bindings.
2. Validate operation, arguments, payload size and sender in the host. Keep raw network and filesystem access out of the renderer.
3. Route progress through the existing event stream. Cancel obsolete subscriptions on navigation. Reject stale replies after a scope or connection change.
4. Exercise cancellation, reconnection, permission denial and malformed responses. Preserve the sandbox, content security policy and separate browser profiles.

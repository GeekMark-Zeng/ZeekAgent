---
status: current
reviewed: 2026-12-22
---

# CoreService HTTP API

[简体中文](api-reference.zh-CN.md) · [Handbook](../../README.md)

[Operations](operations.md) · [Field index](api-models.md) · [Event stream](api-events.md) · [OpenAPI files](openapi/README.md)

Start a [standalone instance](../../guides/core-service.md) for integration work. Use the URL of the active instance. The following reads do not create tasks.

~~~powershell
$base = 'http://127.0.0.1:8765'
Invoke-RestMethod "$base/readyz"
Invoke-RestMethod "$base/api/v1/health"
Invoke-RestMethod "$base/api/v1/capabilities"
$schema = Invoke-RestMethod "$base/openapi.json"
$schema.info
~~~

### Recognize an offline review

Launch the verified candidate using the [recovery guide](../../guides/recovery.md). Use the exact `127.0.0.1` address and port reported by the process. On that listener, `/readyz` returns `mode: history-review` and responses carry `X-ZeekAgent-Mode: history-review`. Check `implemented_operations` in capabilities before reading a resource.

Review accepts only supported GET requests without a body, `If-Match` or `Idempotency-Key`. Mutation requests receive HTTP 403. The event stream keeps the connection alive without dispatching work. Close the review process before offline maintenance or activation.

### Confirm a replay

Use `previewResume` to review the selected checkpoint, filesystem differences and previous effects. For `resumeRun` with `action=replay`, send the exact preview ID, impact digest, checkpoint reference, generation and version. The service rechecks the owner and original inputs before creating a new execution. Earlier checkpoints cannot borrow later answers or an assignment issued after the private work began. Resolve uncertain effects separately.

### Build a request

| Step | Contract to check |
| --- | --- |
| Find an operation | Match the operation ID, method, route and path parameters. |
| Read a resource | Retain the returned version and ETag where supplied. |
| Submit a mutation | Supply required `If-Match` or `Idempotency-Key` headers, current revision and execution generation. |
| Reconnect | Read the current snapshot and continue from its cursor. |

Keep an idempotency key for retries of the same logical request and payload. If versions conflict, inspect the updated state. Resolve a timeout against the accepted operation before submitting another write. Keep request IDs for diagnostics. Read the operation's declared response schema for error details and retry instructions.

The service is local and single-user. Keep model credentials in the provider configuration. Use a separate data directory for integration tests.

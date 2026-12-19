---
status: current
reviewed: 2026-12-19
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

### Build a request

| Step | Contract to check |
| --- | --- |
| Find an operation | Match the operation ID, method, route and path parameters. |
| Read a resource | Retain the returned version and ETag where supplied. |
| Submit a mutation | Supply required `If-Match` or `Idempotency-Key` headers, current revision and execution generation. |
| Reconnect | Read the current snapshot and continue from its cursor. |

Keep an idempotency key for retries of the same logical request and payload. If versions conflict, inspect the updated state. Resolve a timeout against the accepted operation before submitting another write. Keep request IDs for diagnostics. Read the operation's declared response schema for error details and retry instructions.

The service is local and single-user. Keep model credentials in the provider configuration. Use a separate data directory for integration tests.

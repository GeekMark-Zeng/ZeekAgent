---
status: current
reviewed: 2026-12-22
---

# Connect a model

[简体中文](providers-and-models.zh-CN.md) · [Handbook](../README.md)

~~~mermaid
flowchart LR
  A[Integration and protocol] --> L[Check local adapter]
  L --> B[Saved provider]
  B --> C[Model profile]
  C --> D[Session or role]
~~~

1. Open **Settings → Providers & Models**. Choose an integration supported on this machine. Check the protocol, endpoint and account region. Chat Completions, Responses and Messages use different request formats.
2. Save credentials in Studio. Use an environment or cloud identity only when the integration supports it. Keep keys out of prompts, repository files and screenshots.
3. Discover models or enter the exact identifier. Set the context window and output limit from the actual deployment. Discovery can omit capabilities. An input-only limit and a shared context window mean different things.
4. Enable only the features the endpoint supports. Test the saved model and choose it under model assignments or in the composer. A real probe may incur provider charges.

### Local adapter check and model test

The built-in service checks the selected protocol and identity mode before saving a connection. **Connection → Advanced integration → Check local adapter** repeats that offline check. It does not read credentials or send a model request. **Test this model** uses the configured account and can incur charges. An external service supplies its own catalog and manages its own runtime.

A migrated connection can retain an SDK reference. Studio keeps this metadata without installing packages or changing the account. Azure CLI is unavailable in the built-in service. Choose a supported identity explicitly. Apple Foundation Models and SpendGuard stay unavailable on this Windows build.

| Symptom | First check |
| --- | --- |
| Discovery works, inference fails | Protocol, deployment name, endpoint path and account permissions |
| Chat works, tools fail | Tool calling and structured responses with this particular model |
| Requests stop early | Finish reason, reported usage and actual service response |
| Adapter check failed | Verify the protocol and identity, then check that the desktop and service came from the same build |

A user connection can serve several projects. Check references before moving or removing one. A workspace setting can override the default for new work. Track actual provider usage separately from estimates. See [runtime management](core-service.md).

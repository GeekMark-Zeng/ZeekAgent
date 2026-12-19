---
status: current
reviewed: 2026-12-19
---

# Connect a model

[简体中文](providers-and-models.zh-CN.md) · [Handbook](../README.md)

~~~mermaid
flowchart LR
  A[Integration and protocol] --> B[Saved provider]
  B --> C[Model profile]
  C --> D[Session or role]
~~~

1. Open **Settings → Providers & Models**. Choose an integration supported on this machine. Check the protocol, endpoint and account region. Chat Completions, Responses and Messages use different request formats.
2. Save credentials in Studio. Use an environment or cloud identity only when the integration supports it. Keep keys out of prompts, repository files and screenshots.
3. Discover models or enter the exact identifier. Set the context window and output limit from the actual deployment. Discovery can omit capabilities. An input-only limit and a shared context window mean different things.
4. Enable only the features the endpoint supports. Test the saved model and choose it under model assignments or in the composer. A real probe may incur provider charges.

| Symptom | First check |
| --- | --- |
| Discovery works, inference fails | Protocol, deployment name, endpoint path and account permissions |
| Chat works, tools fail | Tool calling and structured responses with this particular model |
| Requests stop early | Finish reason, reported usage and actual service response |
| SDK unavailable | Check the integration's runtime requirements and restart after updating |

A user connection can serve several projects. Check references before moving or removing one. A workspace setting can override the default for new work. Track actual provider usage separately from estimates. See [runtime management](core-service.md).

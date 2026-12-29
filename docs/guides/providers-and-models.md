---
status: current
reviewed: 2026-12-29
---

# Connect a model

[简体中文](providers-and-models.zh-CN.md) · [Handbook](../README.md)

For a first setup, connect a provider, select a model and assign a role. To verify local support first, use the [local adapter check](#local-adapter-check-and-model-test). Discovery, inference and adapter checks access different resources.

~~~mermaid
flowchart LR
  A[Integration and protocol] --> L[Check local adapter]
  L --> B[Saved provider]
  B --> C[Model profile]
  C --> D[Session or role]
~~~

1. Open **Settings → Providers & Models**. Choose an integration supported on this machine. Check the protocol, endpoint and account region. Chat Completions, Responses and Messages use different request formats.
2. Save credentials in Studio. Use an environment or cloud identity only when the integration supports it. Keep keys out of prompts, repository files and screenshots.
3. Discover a model or enter its exact ID. Studio fills in known limits, image support and formats, tool calling, structured output, and reasoning settings. Check the values and save.
4. Choose the model under model assignments or in the composer. Testing a model is optional and may incur charges.

## Roles and scope

| Which call to change | Where to set it | How to check |
| --- | --- | --- |
| Most new sessions | User settings → Model assignments → Default session model | Used in the absence of a more specific choice |
| One project or conversation | Workspace settings or composer | Confirm folder, model and provider before sending |
| Intent classification | Model assignments → Intent classification model | Used only when that classification runs |
| Manual compression | Model assignments → Summary model | Preview may generate extra requests. See [context](context.md) |
| Cross-workspace planning | HyperAgent coordinator model | Also inspect the actual workspace model on each work item |

Global assignments list user-level providers. For workspace-only models, switch settings scope first. When changing models, check support for the tools your task needs.

## Where the defaults come from

Studio uses the provider's model API first, including explicit restrictions. For missing fields it checks documented settings for the matching service and model, then available SDK and offline [models.dev](https://models.dev/) references. The editor shows the sources. Typing a model ID uses local data and never sends your credentials to a reference site.

For private deployments and new models, enter any missing limits from the deployment settings. Distinguish an input-only limit from a shared context window. Leave reasoning effort at the provider default when no specific value is published. Editing a saved profile keeps its overrides. Use **Restore model defaults** to replace them and review the values before saving.

Maintainers can update documented entries in `packages/client-core/providers/reference/official.ts`. To rebuild the offline reference, save the [public catalog](https://models.dev/api.json) locally and run `node tooling/codegen/model-defaults.mjs <local-file>`. Append `--check` to verify the generated data without writing.

**HyperAgent.** Choosing a coordination model binds the provider identity. If a provider is deleted and another takes its name, the old choice stays visible with a warning. Open the model menu to select the intended provider again or choose **Follow user default**. Editing other settings cannot transfer this choice.

### Reading filled-in parameters

| Field | What to verify |
| --- | --- |
| Context and output limits | Shared windows reserve space for output. Input-only capacity does not subtract it again |
| Image input and formats | Both image support and the actual media type must match. A text reference alone does not show that an image was sent |
| Tools and structured output | These are separate capabilities. A chat reply alone proves neither tool execution nor conformance to a requested format |
| Reasoning effort | Inspect supported levels and the default. An unspecified setting preserves provider behavior |

[Client field resolution](../../packages/client-core/providers/model-defaults.ts) and [service-side reference data](../../resources/providers/model-profiles/README.md) have different coverage. An unknown capability is unconfirmed.

## Local adapter check and model test

The built-in service checks the selected protocol and identity mode before saving a connection. **Connection → Advanced integration → Check local adapter** repeats that offline check. It does not read credentials or send a model request. **Test this model** uses the configured account and can incur charges. An external service supplies its own catalog and manages its own runtime.

A migrated connection can retain an SDK reference. Studio keeps this metadata without installing packages or changing the account. Apple Foundation Models and SpendGuard stay unavailable on this Windows build.

## Azure sign-in

Azure OpenAI and Azure AI Chat Completions can have an available protocol while the Azure CLI identity remains restricted. The built-in service cannot verify the full CLI installation, including the modules loaded by its launcher. It keeps a saved selection inactive. To use the connection, explicitly select an identity you are authorized to use. The service never tries another account or credential automatically.

| [Windows distribution](https://learn.microsoft.com/cli/azure/install-azure-cli-windows) | Built-in service behavior |
| --- | --- |
| Fixed-location MSI | The path and launcher alone do not establish the identity of all loaded code. Sign-in stays disabled. |
| ZIP, custom directory or older launcher | The service does not discover or run a CLI from those locations or the system search path. |

Run `zeekagent provider-runtime --integration azurechatopenai` or use `azureaichatcompletionsmodel` to inspect the restriction offline. Protocol availability and `restricted_identities` are reported separately. Verification covered local restrictions and saved settings only. It did not launch Azure CLI, access account caches or verify a live cloud identity.

## Model connections on Windows

The native service uses the proxy settings in its startup environment for model discovery, inference and embeddings. If no proxy or bypass variables are set, it reads the [current user's manual proxy and exceptions](https://learn.microsoft.com/en-us/windows/win32/api/winhttp/nf-winhttp-winhttpgetieproxyconfigforcurrentuser). Local model servers on loopback connect directly. The service does not run automatic configuration scripts or accept credentials in proxy URLs.

`NO_PROXY` accepts host names, wildcard patterns and IPv4 or IPv6 networks in CIDR notation. Network rules only match literal IP addresses. They never trigger a DNS lookup. If a rule is invalid, correct the service's proxy settings before trying again. No direct connection is attempted as a fallback.

## Troubleshoot a connection

| Symptom | First check |
| --- | --- |
| Discovery cannot connect | Check the endpoint and the service's proxy and bypass settings. Restart the service after changing its environment. A request with an unknown outcome needs reconciliation before any retry. |
| Discovery works, inference fails | Protocol, deployment name, endpoint path and account permissions |
| Chat works, tools fail | Check tool calling and [actor permissions](../architecture/model-input.md), then any structured output the task needs |
| Requests stop early | Finish reason, reported usage and actual service response |
| Adapter check failed | Verify the protocol and identity, then check that the desktop and service came from the same build |

A user connection can serve several projects. Check references before moving or removing one. A workspace setting can override the default for new work. Track actual provider usage separately from estimates. See [runtime management](core-service.md).

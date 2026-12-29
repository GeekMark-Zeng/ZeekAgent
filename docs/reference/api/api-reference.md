---
status: current
reviewed: 2026-12-29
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

## Follow a session through execution

| Question | First lookup | Next |
| --- | --- | --- |
| Is an operation available? | [getCapabilities](operations.md#getcapabilities) | `implemented_operations` and backend declarations |
| What happened to a submitted draft? | [createSessionFromMessage](operations.md#createsessionfrommessage) or [createTurn](operations.md#createturn) | Inspect `run_id`, `generation` and links on [RunAccepted](api-models.md#runaccepted) |
| Why do capacity and sources differ? | [getSessionContextWindow](operations.md#getsessioncontextwindow) | Compare `message_sources`, `instruction_sources` and version in [getSessionContext](operations.md#getsessioncontext) |
| Which mode and how many tokens? | [getRunMetrics](operations.md#getrunmetrics) | Inspect `harness_mode`, `activity`, `usage` and `partial_usage` in [RunMetrics](api-models.md#runmetrics) |
| What changed? | [getRunChanges](operations.md#getrunchanges) | [listCheckpoints](operations.md#listcheckpoints) → [getCheckpointDetails](operations.md#getcheckpointdetails) |
| How many work items were dispatched? | [getHyperObjective](operations.md#gethyperobjective) | Filter [listHyperTasks](operations.md#listhypertasks) by `objective_id` and follow [workspace reports](operations.md#listhypertaskreports) |
| How do I reconnect? | [getRunSnapshot](operations.md#getrunsnapshot) | Resume [events](api-events.md) without resending the task |

New sessions return [SessionStarted](api-models.md#sessionstarted) with the receipt under `run`. In an existing session, `createTurn` returns the receipt directly. A `202` records admission. Read the run to learn its outcome.

### Read-only example

Reuse `$base` above on your own standalone service. Inspect the context estimate for one unarchived session and skip the query if there are none. This example creates no session or model call and leaves history intact.

~~~powershell
$page = Invoke-RestMethod "$base/api/v1/sessions?limit=1&archived=false"
if ($page.items.Count -gt 0) {
    $sid = [uri]::EscapeDataString($page.items[0].id)
    $window = Invoke-RestMethod "$base/api/v1/sessions/$sid/context/window"
    $window | Select-Object status, context_epoch, context_version, estimated_input_tokens, remaining_tokens
}
~~~

For `status` of `unavailable` inspect `diagnostics` first. Display sources with the window only when session, context epoch and version agree. See [context architecture](../../architecture/context.md).

## Recognize an offline review

Launch the verified candidate using the [recovery guide](../../guides/recovery.md). Use the exact `127.0.0.1` address and port reported by the process. On that listener, `/readyz` returns `mode: history-review` and responses carry `X-ZeekAgent-Mode: history-review`. Check `implemented_operations` in capabilities before reading a resource.

Review accepts only supported GET requests without a body, `If-Match` or `Idempotency-Key`. Mutation requests receive HTTP 403. The event stream keeps the connection alive without dispatching work. Close the review process before offline maintenance or activation.

## Editing context and replaying work

[compressContext](operations.md#compresscontext) and [clearContext](operations.md#clearcontext) require both `If-Match` and `Idempotency-Key`. Match `expected_context_version` to the observed version. Compression `preview` and `apply` are separate actions. Apply must reference the same `preview_id`.

### Confirm a replay

Use `previewResume` to review the selected checkpoint, filesystem differences and previous effects. For `resumeRun` with `action=replay`, send the exact preview ID, impact digest, checkpoint reference, generation and version. The service rechecks the owner and original inputs before creating a new execution. Earlier checkpoints cannot borrow later answers or an assignment issued after the private work began. Resolve uncertain effects separately.

## Build a request

| Step | Contract to check |
| --- | --- |
| Find an operation | Match the operation ID, method, route and path parameters. |
| Read a resource | Retain the returned version and ETag where supplied. |
| Submit a mutation | Supply required `If-Match` or `Idempotency-Key` headers, current revision and execution generation. |
| Reconnect | Read the current snapshot and continue from its cursor. |

Keep an idempotency key for retries of the same logical request and payload. If versions conflict, inspect the updated state. Resolve a timeout against the accepted operation before submitting another write. Keep request IDs for diagnostics. Read the operation's declared response schema for error details and retry instructions.

The service is local and single-user. Keep model credentials in the provider configuration. Use a separate data directory for integration tests.

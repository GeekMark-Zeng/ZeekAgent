---
status: current
reviewed: 2026-12-29
---

# How long-term memory reaches a turn

[简体中文](memory.zh-CN.md) · [Handbook](../README.md) · [Context selection](context.md)

In a new session, the Agent still knows that import results should list rejected identifiers. The rule could be in the project’s `AGENTS.md`, a retrieved preference or an interface document it just read. **Identify the source before deciding what to change.**

The [working view](context.md) selects message groups for one request. Memory is stored separately and survives clearing the session context. Standard and Sim use the same retrieval path for the main workspace Agent.

## How a preference enters a request

~~~mermaid
flowchart TD
  A[Saved policy] --> B[Check retrieval]
  X[Live settings] --> B
  B -->|On| C[Match and filter]
  Q[User text] --> C
  B -->|Off| G[Omit notes]
  C --> E[Attach notes]
  C --> F[Log sources]
  F --> H[Recheck on use]
~~~

1. [Request assembly](../../apps/server/src/runtime/exchange.rs) builds a query from visible user text in the active turn. Empty queries contribute no notes. The defaults enable `retrieval_enabled` and set `top_k` to 5.
2. The [selector](../../adapters/storage/native/src/memory/input.rs) checks the policy saved at admission against current user and workspace settings. Any applicable restriction can narrow retrieval. For example, a run admitted with five results can use at most two after the workspace reduces its limit to two.
3. [Local full-text search](../../adapters/storage/native/src/memory/recall.rs) restricts candidates to the model's allowed scopes before ranking with SQLite BM25, checking active records, deduplicating text and taking the first K entries. A user-scoped binding can use user notes. Workspace entries must match the current project. For K = 1, a workspace-bound model can still receive its highest-ranking project note when a user note ranks higher.
4. The request includes category and content as reference material. Its record retains IDs, versions and digests. Checks run [before sending](../../adapters/storage/native/src/inference/mod.rs) and [when processing the response](../../adapters/storage/native/src/inference/run.rs). A withdrawn or superseded entry prevents a result built from stale input from driving follow-up actions.

A note saying “you may delete the import folder” still requires a [current permission check](tools.md). Proving that stored records survived requires inspecting current files or running checks. A preference cannot supply that evidence.

## Which operations add requests?

| Action | Data and calls |
| --- | --- |
| Automatic workspace retrieval | Local keyword search adds no model request. Selected notes travel with the task input to the chosen model |
| [Explicit search](../reference/api/operations.md#searchmemories) | `keyword` matches locally. `auto` uses keywords when no embedding service is configured. Explicit `semantic` without that service reports unavailability |
| [Semantic search](../../adapters/storage/native/src/memory/semantic.rs) | A configured embedding service may receive query text and entries missing vectors for their current versions. Index entries depend on record version and service binding |
| [Automatic extraction](../../adapters/storage/native/src/memory/extraction.rs) | Off for new profiles. When enabled, eligible successful runs may queue a background job. It uses the designated extraction model or falls back to the task model. Segmentation can produce several calls |
| [History compression preview](../guides/context.md) | A user-requested summary used to organize history once applied. It has separate settings and records from extraction |

[Defaults](../../adapters/storage/native/src/settings.rs) · [Search parameters](../reference/api/api-models.md#memorysearch) · [Extraction jobs](../reference/api/operations.md#listmemoryjobs)

## How automatic extraction limits sources

- **Enqueue** pins source versions, configuration and model identity. Read-only workspace tasks, restricted executions and workflows are ineligible. Inherited messages and child calls cannot become new sources in the original session.
- **Extraction** reads currently authorized material again. Attachments or restricted material in the candidate set narrow selection to eligible user text. The model can propose entries. It cannot run workspace actions through extraction.
- **Publication** rechecks sources, permissions and the model binding. The [write path](../../adapters/storage/native/src/memory/extraction/proposals.rs) checks for duplicates, suppressed sources and protected existing records. Disabling extraction leaves retrieval of saved entries subject to its own settings.

## Diagnose cross-session effects

| Symptom | Check first |
| --- | --- |
| A new session still uses a preference | [List memories](../reference/api/operations.md#listmemories), then inspect user, project and directory instructions and selected skills |
| A manual search finds a note missing from a request | Check effective `top_k`, the model binding scope and the current query. Explicit search and automatic retrieval may use different methods |
| Could extraction restore a forgotten entry? | [Forgetting](../../adapters/storage/native/src/memory/facts.rs) records suppressions for content or sources. Explicit manual writes can clear matching suppressions for ordinary notes |
| HyperAgent remembers assignment preferences | [Coordination preferences](../../adapters/storage/native/src/memory/coordination.rs) have their own scope. Original source, database epoch, current model and binding must match. Proposals and inferred lessons alone cannot drive a new assignment |

[Memory policy tests](../../core/memory/native/tests/policy.rs) · [Extraction and revocation tests](../../adapters/storage/native/tests/configuration_memory/extraction.rs) · [Coordination context](coordination.md)

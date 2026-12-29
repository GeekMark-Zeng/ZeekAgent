---
status: current
reviewed: 2026-12-29
---

# Subscribe to events

[简体中文](api-events.zh-CN.md) · [Handbook](../../README.md)

Open `GET /api/v1/events` as `text/event-stream`. Each `data` contains one JSON event. Choose at most one of `session_id` and `run_id`. Omit both for the service stream.

## Select a scope

| Surface | Query | First connection |
| --- | --- | --- |
| Service state | Omit both filters | Subscribe live and check current state |
| One session | `session_id` | Same sequence scoped to the session |
| One run | `run_id` | Retained events can replay. Align the stream with the snapshot and cursor |

## Combine snapshots and new events

~~~mermaid
sequenceDiagram
  participant C as Client
  participant S as CoreService
  C->>S: Open event stream
  C->>S: Fetch current state
  S-->>C: Snapshot and cursor
  S-->>C: Committed events
  C->>S: Reconnect with Last-Event-ID
~~~

## Handle reconnects and duplicates

Buffer events while loading the snapshot. Use the committed snapshot as a baseline, then apply buffered updates by position.

- Treat `id` as opaque and `sequence` as commit order. Filtering creates gaps. Use the last successfully applied cursor for reconnect. A nonempty `Last-Event-ID` overrides `after`.
- Delivery can repeat. Deduplicate within the database epoch and respect run generation and attempt identity. Show streamed output provisionally until its persisted message arrives.
- On 410, use the returned snapshot URL and cursor. For a run, see `GET /api/v1/runs/{run_id}/snapshot`. On a filter mismatch, re-establish the intended scope. Discard cursors after a database epoch change.

See the [operation catalog](operations.md#streamevents).

**Example.** A single run receives sequences 101, 103 and 103. Sequence 102 may belong to a different run. Apply the duplicate 103 only once and reconnect with the last successfully applied opaque cursor. Never synthesize a cursor from the sequence number.

[Server stream](../../../adapters/api/native/src/stream.rs) · [Client event positions](../../../packages/client-core/events/event-position.ts) · [Run snapshots](../../../packages/client-core/runs/run-snapshot.ts)

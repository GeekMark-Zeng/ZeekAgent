---
status: current
reviewed: 2026-12-19
---

# Subscribe to events

[简体中文](api-events.zh-CN.md) · [Handbook](../../README.md)

Open `GET /api/v1/events` as `text/event-stream`. Each `data` contains one JSON event. Choose at most one of `session_id` and `run_id`. Omit both for the service stream.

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

- The first run subscription can replay retained events. Service and session subscriptions start live. Buffer events while loading the snapshot.
- Treat `id` as opaque and `sequence` as commit order. Filtering creates gaps. Use the last successfully applied cursor for reconnect. A nonempty `Last-Event-ID` overrides `after`.
- Delivery can repeat. Deduplicate within the database epoch and respect run generation and attempt identity. Show streamed output provisionally until its persisted message arrives.
- On 410, use the returned snapshot URL and cursor. For a run, see `GET /api/v1/runs/{run_id}/snapshot`. On a filter mismatch, re-establish the intended scope. Discard cursors after a database epoch change.

See the [operation catalog](operations.md#streamevents).

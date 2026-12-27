import { request as sendServiceRequest } from "../../packages/desktop-bridge/channel-client";
import { afterEach, expect, it, vi } from "vitest";
import type { RequestOptions } from "../../packages/desktop-bridge/channel-client";
import { EventRefresh } from "../../packages/client-core/events/event-refresh";
import { CoreApi } from "../../packages/client-core/api";
import type { ServiceEvent } from "../../packages/client-sdk/protocol";
afterEach(() => vi.useRealTimers());

it.each(["run.finished", "recovery.required"])(
  "refreshes only the owning checkpoint list when %s changes replay eligibility",
  type => {
    vi.useFakeTimers();
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    for (const session_id of ["s1", "s2"]) api.watch("listCheckpoints", { path: { session_id } });
    const read = vi.spyOn(api, "read").mockResolvedValue({});
    const queue = new EventRefresh(api);
    queue.accept(event(type, {}));
    vi.advanceTimersByTime(250);
    expect(read.mock.calls.map(([, opts]) => opts?.path?.session_id)).toEqual(["s1"]);
    queue.dispose();
  },
);

it("refreshes conversation markers for native progress preferences without reloading dispatch or history", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  api.watch("getHyperNotificationPreferences");
  api.watch("listHyperNotifications", { query: { limit: 0, include_reminder_count: true } });
  api.watch("listHyperConversations", { query: { include_activity: true } });
  api.watch("getHyperConversation", { path: { conversation_id: "stock" }, query: { include_activity: true } });
  api.watch("listHyperConversationTurns", { path: { conversation_id: "stock" } });
  api.watch("listHyperTasks", { query: { objective_id: "stock" } });
  api.watch("getHyperAgent");
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  const resource = { resource_kind: "hyper_notification_preferences", resource_id: "hyperagent" };
  queue.accept(event("configuration.changed", { ...resource, version: 2, progress_visibility_changed: true }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op]) => op).sort()).toEqual([
    "getHyperConversation", "getHyperNotificationPreferences", "listHyperConversations", "listHyperNotifications",
  ]);
  read.mockClear();
  queue.accept(event("configuration.changed", { ...resource, version: 3, progress_visibility_changed: false }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op]) => op).sort()).toEqual(["getHyperNotificationPreferences", "listHyperNotifications"]);
  queue.dispose();
});

it("propagates reminder settings across clients without reloading read history or another objective's preview", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const badge = { query: { limit: 0, include_reminder_count: true } };
  api.watch("listHyperNotifications", badge);
  api.watch("listHyperNotifications", { query: { unread_only: true, limit: 30 } });
  api.watch("getHyperNotificationPreferences");
  for (const objective_id of ["stock", "other"]) api.watch("getHyperLatestProgressReport", { path: { objective_id } });
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("configuration.changed", { resource_kind: "hyper_notification_preferences", resource_id: "hyperagent" }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op, options]) => [op, options])).toEqual([
    ["getHyperNotificationPreferences", {}], ["listHyperNotifications", badge],
  ]);
  read.mockClear();
  queue.accept(event("hyper.task.changed", { objective_id: "stock", task_id: "inventory" }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls).toEqual([["getHyperLatestProgressReport", { path: { objective_id: "stock" } }, true]]);
  queue.dispose();
});

it.each([
  ["read receipt", { messages_read: true }, ["listHyperNotifications"]],
  ["new turn", {}, ["listHyperConversationTurns", "listHyperConversationInputs"]],
] as const)("refreshes only the affected conversation and its indexes for a %s", (_, payload, expected) => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const conversation_id = "shipment";
  const badge = { query: { limit: 0, include_reminder_count: true } };
  api.watch("listHyperConversations");
  api.watch("listHyperNotifications", badge);
  api.watch("listHyperNotifications", { query: { objective_id: "other", pending_only: true } });
  api.watch("listProviders");
  api.watch("listWorkspaces");
  api.watch("getSessionContextWindow", { path: { session_id: "archive" } });
  api.watch("getMessage", { path: { message_id: "pinned" } });
  for (const id of [conversation_id, "other"]) {
    const path = { conversation_id: id };
    api.watch("getHyperConversation", { path });
    api.watch("listHyperConversationTurns", { path });
    api.watch("listHyperConversationInputs", { path });
  }
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  for (let index = 0; index < 5; index++) {
    queue.accept(event("hyper.conversation.changed", { conversation_id, ...payload }));
  }
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([operation]) => operation).sort()).toEqual(
    ["listHyperConversations", "getHyperConversation", ...expected].sort(),
  );
  for (const [operation, options] of read.mock.calls) {
    if (operation === "listHyperNotifications") expect(options).toEqual(badge);
    else if (operation !== "listHyperConversations") expect(options?.path).toEqual({ conversation_id });
  }
  queue.dispose();
});

it("rechecks cross-conversation visibility when a deletion follows a scoped receipt", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const path = { objective_id: "old-goal" };
  api.watch("getHyperObjective", { path });
  api.watch("listHyperTasks", { query: { workspace_id: "east" } });
  api.watch("listHyperConversations");
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("hyper.conversation.changed", { conversation_id: "active", messages_read: true }));
  queue.accept(event("hyper.conversation.changed", { conversation_id: "retired", deleted: true }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([operation]) => operation).sort()).toEqual([
    "getHyperObjective", "listHyperConversations", "listHyperTasks",
  ]);
  queue.dispose();
});

it("refreshes shared slots once for a burst and updates the preparing workspace queue", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  api.watch("getHyperAgent");
  for (const objective_id of ["cargo", "unrelated"])
    api.watch("listHyperTasks", { query: { objective_id } });
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("run.status", { status: "running" }));
  queue.accept({ ...event("run.status", { status: "waiting_input" }), run_id: "other" });
  queue.accept(event("hyper.dispatch.changed", { objective_id: "cargo", task_id: "ship", state: "leased" }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op, opts]) => [op, opts?.query?.objective_id]).sort())
    .toEqual([["getHyperAgent", undefined], ["listHyperTasks", "cargo"]]);
  read.mockClear();
  for (const type of ["token.usage", "message.delta", "process.output"])
    queue.accept(event(type, {}));
  vi.advanceTimersByTime(250);
  expect(read).not.toHaveBeenCalled();
  queue.dispose();
});
function event(type: string, payload: Record<string, unknown>): ServiceEvent {
  return {
    type,
    payload,
    event_id: crypto.randomUUID(),
    sequence: 1,
    timestamp: "",
    run_id: "r1",
    session_id: "s1",
  };
}

it("checks the owner of pinned replies and working copies before refreshing for a new session", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const session_id of ["opening", "archive"]) {
    const message = { path: { message_id: "reply-" + session_id } };
    const copy = { path: { copy_id: "baseline-" + session_id } };
    api.watch("getMessage", message);
    api.watch("getWorkingCopy", copy);
    api.set("getMessage", message, { session_id, id: message.path.message_id, status: "completed" });
    api.set("getWorkingCopy", copy, { session_id, id: copy.path.copy_id, status: "ready" });
  }
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept({
    ...event("configuration.changed", { resource_kind: "session", resource_id: "opening", version: 1 }),
    session_id: "opening", run_id: undefined,
  });
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op, opts]) => [op, opts?.path]).sort()).toEqual([
    ["getMessage", { message_id: "reply-opening" }],
    ["getWorkingCopy", { copy_id: "baseline-opening" }],
  ]);
  queue.dispose();
});

it("refreshes new sessions and fork trees without reloading unrelated history or provider catalogs", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  api.watch("listSessions");
  api.watch("listHyperAgents");
  api.watch("listProviders", { query: { scope: "user" } });
  api.watch("listWorkspaces");
  api.watch("getWorkspaceAvailability", { path: { workspace_id: "ledger" } });
  api.watch("getHyperNotificationPreferences");
  api.watch("getSessionTree", { path: { session_id: "parent" } });
  for (const session_id of ["new-a", "new-b", "history"]) {
    api.watch("getSessionContextWindow", { path: { session_id } });
  }
  api.watch("getRun", { path: { run_id: "older-run" } });
  api.set("getRun", { path: { run_id: "older-run" } }, { id: "older-run", session_id: "history" });
  api.watch("listApprovals");
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  for (const session_id of ["new-a", "new-b"]) queue.accept({
    ...event("configuration.changed", { resource_kind: "session", resource_id: session_id, version: 1 }),
    session_id, run_id: undefined,
  });
  queue.accept(event("approval.request", {}));
  vi.advanceTimersByTime(250);
  const requested = read.mock.calls.map(([op, opts]) => [op, opts?.path?.session_id || ""]);
  expect(requested).toContainEqual(["listSessions", ""]);
  expect(requested).toContainEqual(["listHyperAgents", ""]);
  expect(requested.filter(([op]) => op === "listApprovals")).toEqual([["listApprovals", ""]]);
  expect(requested).toContainEqual(["getSessionTree", "parent"]);
  expect(requested.filter(([op]) => op === "getSessionContextWindow").sort()).toEqual([
    ["getSessionContextWindow", "new-a"], ["getSessionContextWindow", "new-b"],
  ]);
  expect(requested.map(([op]) => op)).not.toContain("getRun");
  expect(requested.filter(([op]) => [
    "listProviders", "listWorkspaces", "getWorkspaceAvailability", "getHyperNotificationPreferences",
  ].includes(String(op)))).toEqual([]);
  queue.dispose();
});

it.each([
  ["attempt.started", "model", ["listAttempts", "getRunOutputRate"]],
  ["attempt.finished", "model", ["listAttempts", "getRunOutputRate", "getRun", "listInvocations", "getInvocation"]],
  ["attempt.started", "tool", ["listAttempts"]],
  ["attempt.finished", "graph", ["listAttempts"]],
] as const)("refreshes only the affected readers for %s (%s)", (type, kind, expected) => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const run_id of ["r1", "another"]) {
    for (const op of ["listAttempts", "getRunOutputRate", "getRun", "listInvocations"] as const) {
      api.watch(op, { path: { run_id } });
    }
  }
  for (const invocation_id of ["worker-a", "worker-b", "unrelated"]) {
    api.watch("getInvocation", { path: { invocation_id } });
  }
  api.watch("listMessages", { path: { session_id: "long-history" } });
  api.watch("listHyperTasks", { query: { objective_id: "another-board" } });
  api.watch("listSessions");
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  for (const invocation_id of ["worker-a", "worker-b"]) {
    queue.accept({ ...event(type, { kind }), invocation_id });
  }
  vi.advanceTimersByTime(250);
  const requested = read.mock.calls.map(([op, opts]) => [op, opts?.path?.run_id || opts?.path?.invocation_id]);
  const matching = expected.flatMap((op) =>
    op === "getInvocation" ? [[op, "worker-a"], [op, "worker-b"]] : [[op, "r1"]],
  );
  expect(requested.sort()).toEqual(matching.sort());
  queue.dispose();
});

it("refreshes open workspace intake and queue views when another client pauses new dispatches", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const workspace_id of ["paused", "other"]) {
    api.watch("getHyperWorkspacePolicy", { path: { workspace_id } });
    api.watch("listHyperTasks", { query: { workspace_id } });
    const detail = { path: { task_id: workspace_id + "-item" } };
    api.set("getHyperTask", detail, { workspace_id });
    api.watch("getHyperTask", detail);
  }
  api.watch("listHyperTasks");
  api.watch("getHyperAgent");
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  const changed = event("configuration.changed", { resource_kind: "hyper_workspace_policy", resource_id: "paused" });
  queue.accept(changed);
  queue.accept(changed);
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([name, options]) => [
    name, options?.path?.workspace_id || options?.path?.task_id || options?.query?.workspace_id || "",
  ]).sort()).toEqual([
    ["getHyperWorkspacePolicy", "paused"], ["getHyperTask", "paused-item"],
    ["listHyperTasks", "paused"], ["listHyperTasks", ""],
  ].sort());
  queue.dispose();
  vi.useRealTimers();
});

it("refreshes only the affected original operations and run after remote reconciliation", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  api.watch("listHyperObjectives");
  for (const run_id of ["r1", "other"]) {
    api.watch("getRun", { path: { run_id } });
    api.watch("listRunOperations", { path: { run_id } });
    api.watch("listRunUnknownOperations", { path: { run_id, session_id: "s1" } });
    for (const operation_id of ["one", "two", "untouched"]) {
      api.watch("getRunUnknownOperation", { path: { run_id, session_id: "s1", operation_id } });
    }
  }
  for (const operation_id of ["one", "two", "untouched"]) api.watch("getOperation", { path: { operation_id } });
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  for (const operation_id of ["one", "one", "two"]) queue.accept(event("run.recovery.changed", {
    operation_id, operation_version: 4, operation_generation: 1, status: "failed", source: "user",
  }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([name, options]) => [
    name, options?.path?.run_id || "", options?.path?.operation_id || "",
  ]).sort()).toEqual([
    ["getRun", "r1", ""], ["listRunOperations", "r1", ""], ["listRunUnknownOperations", "r1", ""],
    ["getOperation", "", "one"], ["getOperation", "", "two"],
    ["getRunUnknownOperation", "r1", "one"], ["getRunUnknownOperation", "r1", "two"],
  ].sort());
  queue.dispose();
});

it("rechecks the open recovery panel when the original native process finishes", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const run_id of ["r1", "another"]) {
    api.watch("listRunUnknownOperations", { path: { session_id: "s1", run_id } });
  }
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("process.status", { status: "failed", process_id: "packing", version: 4 }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([name, options]) => [name, options?.path?.run_id]))
    .toEqual([["listRunUnknownOperations", "r1"]]);
  queue.dispose();
});
it.each(["run.finished", "recovery.required"])(
  "refreshes child outcomes when the parent reports %s",
  (type) => {
    vi.useFakeTimers();
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const refresh = vi.spyOn(api, "refresh");
    const queue = new EventRefresh(api);
    queue.accept(event(type, {}));
    vi.advanceTimersByTime(250);
    const operations = refresh.mock.calls.map(([operation]) => operation);
    expect(operations).toContain("listInvocations");
    expect(operations).toContain("listAgentTasks");
    queue.dispose();
  },
);
it("refreshes task state and delivery receipts when a background subagent changes", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const refresh = vi.spyOn(api, "refresh");
  const queue = new EventRefresh(api);
  queue.accept(event("subagent.event", { status: "message_delivered" }));
  vi.advanceTimersByTime(250);
  expect(refresh.mock.calls.map(([operation]) => operation)).toContain(
    "listAgentTasks",
  );
  expect(refresh.mock.calls.map(([operation]) => operation)).toContain(
    "listAgentTaskMessages",
  );
  queue.dispose();
});
it("refreshes a waiting parent even when its public status remains running", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const refresh = vi.spyOn(api, "refresh");
  const queue = new EventRefresh(api);
  queue.accept(
    event("run.status", { status: "running", awaiting_children: false }),
  );
  vi.advanceTimersByTime(250);
  refresh.mockClear();
  queue.accept(
    event("run.status", { status: "running", awaiting_children: true }),
  );
  vi.advanceTimersByTime(250);
  expect(refresh.mock.calls.map(([operation]) => operation)).toContain(
    "getRun",
  );
  queue.dispose();
});

it("refreshes each visible global inventory once for a burst from different sessions", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  api.watch("listSessions");
  api.watch("listHyperAgents", { query: { limit: 50 } });
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  for (const id of ["1", "2", "3"]) {
    queue.accept({
      ...event("run.status", { status: "running" }),
      run_id: "r" + id,
      session_id: "s" + id,
    });
  }
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([operation]) => operation).sort()).toEqual([
    "listHyperAgents",
    "listSessions",
  ]);
  queue.dispose();
});

it("coalesces objective changes without reading other objectives or project sessions", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  api.watch("listHyperObjectives");
  for (const objective_id of ["one", "two"]) {
    api.watch("getHyperObjective", { path: { objective_id } });
    api.watch("listHyperObjectiveInputs", { path: { objective_id } });
  }
  api.watch("listSessions");
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  for (const name of [
    "hyper.input.changed",
    "hyper.objective.changed",
    "hyper.input.changed",
  ]) {
    queue.accept(event(name, { objective_id: "two" }));
  }
  vi.advanceTimersByTime(250);
  expect(
    read.mock.calls
      .map(([op, opts]) => [op, opts?.path?.objective_id ?? ""])
      .sort(),
  ).toEqual([
    ["getHyperObjective", "two"],
    ["listHyperObjectiveInputs", "two"],
    ["listHyperObjectives", ""],
  ]);
  queue.dispose();
});

it("delivers new notices ahead of the ordinary refresh batch and reads each visible scope once", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const objective_id of ["release", "unrelated"]) {
    api.watch("listHyperNotifications", { query: { objective_id } });
  }
  api.watch("getHyperAgent");
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("run.status", { status: "running" }));
  for (const notification_id of ["first", "second", "second"]) {
    queue.accept(event("hyper.notification.published", { objective_id: "release", notification_id }));
    vi.advanceTimersByTime(10);
  }
  vi.advanceTimersByTime(10);
  expect(read.mock.calls.map(([op, options]) => [op, options?.query]))
    .toEqual([["listHyperNotifications", { objective_id: "release" }]]);
  vi.advanceTimersByTime(210);
  expect(read.mock.calls.map(([op]) => op)).toEqual(["listHyperNotifications", "getHyperAgent"]);
  queue.accept(event("hyper.notification.published", { objective_id: "release", notification_id: "third" }));
  queue.dispose();
  vi.advanceTimersByTime(250);
  expect(read).toHaveBeenCalledTimes(2);
});

it("checks a notice backlog once ahead of the normal refresh without reloading other panels", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const watched = { query: { objective_id: "release" } };
  api.watch("listHyperNotifications", watched);
  api.watch("listHyperNotifications", { query: { objective_id: "unrelated" } });
  api.watch("listHyperConversations");
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  const replay = () => {
    for (let index = 0; index < 100; index++) {
      queue.accept(event("hyper.notification.changed", {
        objective_id: "release", notification_id: "older", semantic_revision: 1,
      }));
    }
  };
  replay();
  vi.advanceTimersByTime(125);
  expect(read.mock.calls).toEqual([["listHyperNotifications", watched, true]]);
  replay();
  vi.advanceTimersByTime(124);
  expect(read).toHaveBeenCalledTimes(1);
  vi.advanceTimersByTime(1);
  expect(read.mock.calls.slice(1).map(([operation]) => operation).sort())
    .toEqual(["listHyperConversations", "listHyperNotifications"]);
  replay();
  queue.dispose();
  vi.advanceTimersByTime(250);
  expect(read).toHaveBeenCalledTimes(3);
});

it("looks ahead during replay even when the cached page covers the old events", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const view = { query: { conversation_id: "harbor", include_event_position: true } };
  api.watch("listHyperNotifications", view);
  api.set("listHyperNotifications", view, { items: [], event_position: { database_epoch: "db", sequence: 99 } });
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  const publish = (sequence: number) => queue.accept({
    ...event("hyper.notification.changed", { objective_id: "release", database_epoch: "db" }),
    sequence,
  });
  for (let sequence = 1; sequence <= 20; sequence++) publish(sequence);
  vi.advanceTimersByTime(125);
  expect(read.mock.calls).toEqual([["listHyperNotifications", view, true]]);
  api.set("listHyperNotifications", view, {
    items: [{ id: "new" }], event_position: { database_epoch: "db", sequence: 105 },
  });
  for (let sequence = 21; sequence <= 99; sequence++) publish(sequence);
  queue.accept({
    ...event("hyper.notification.published", { objective_id: "release", database_epoch: "db" }),
    sequence: 105,
  });
  vi.advanceTimersByTime(250);
  expect(read).toHaveBeenCalledTimes(1);
  queue.dispose();
});

it("reloads visible conversation titles when the first plan arrives", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  api.watch("listHyperConversations");
  api.watch("getHyperConversation", { path: { conversation_id: "handoff" } });
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("hyper.objective.changed", { objective_id: "release", version: 2, plan_available: true }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op]) => op).sort()).toEqual(["getHyperConversation", "listHyperConversations"]);
  queue.dispose();
});

it("refreshes the affected chat's delegated replies once when a plan and its receipt arrive together", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const conversation_id of ["harbor", "other"]) {
    const path = { conversation_id };
    const full = { path, query: { include_receipts: true } };
    api.watch("listHyperConversationTurns", full);
    api.watch("listHyperConversationTurns", { path });
    api.set("listHyperConversationTurns", full, { items: [{
      id: "turn", input_id: "input", objective_id: conversation_id === "harbor" ? "engine" : "billing",
    }] });
  }
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("hyper.input.changed", { objective_id: "engine", input_id: "input" }));
  queue.accept(event("hyper.objective.changed", { objective_id: "engine", plan_available: true }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op, options]) => [op, options?.path, options?.query]))
    .toEqual([["listHyperConversationTurns", { conversation_id: "harbor" }, { include_receipts: true }]]);
  queue.dispose();
});

it("refreshes an active work item and its filtered queue without loading its neighbours", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const task_id of ["first", "second"]) {
    api.watch("getHyperTask", { path: { task_id }, query: { objective_id: "goal" } });
  }
  for (const objective_id of ["goal", "unrelated"])
    api.watch("listHyperTasks", { query: { objective_id, activity: "running" } });
  api.watch("listHyperObjectiveInputs", { path: { objective_id: "goal" } });
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  for (const run_status of ["running", "waiting_input", "waiting_input"])
    queue.accept(event("hyper.task.changed", { objective_id: "goal", task_id: "first", run_status }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op, opts]) => [op, opts?.path?.task_id || opts?.query?.objective_id]).sort())
    .toEqual([["getHyperTask", "first"], ["listHyperTasks", "goal"]]);
  queue.dispose();
});

it("refreshes only the coordination memory and decision sources that refer to the changed entry", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  api.watch("listHyperMemories", {});
  api.watch("listMemories", {});
  for (const memory_id of ["east", "west"]) {
    api.watch("getHyperMemory", { path: { memory_id } });
    const opts = { path: { objective_id: "goal", receipt_id: memory_id } };
    api.watch("listHyperContextSources", opts);
    api.set("listHyperContextSources", opts, { items: [{ kind: "memory", resource_id: memory_id }] });
  }
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("memory.changed", {namespace:"coordination", memory_id:"west", version:2, action:"deleted"}));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op, opts]) => [op, opts?.path?.receipt_id ?? opts?.path?.memory_id ?? ""]).sort())
    .toEqual([["getHyperMemory", "west"], ["listHyperContextSources", "west"], ["listHyperMemories", ""]]);
  queue.dispose();
});

it("rechecks open lessons when their reporting task changes without refreshing unrelated memories", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const lesson = { id: "lesson", basis: { objective_id: "cargo", report: { id: "one", task_id: "ferry" } } };
  const other = { id: "another", basis: { objective_id: "cargo", report: { id: "two", task_id: "supply" } } };
  for (const row of [lesson, other]) {
    const options = { path: { memory_id: row.id } };
    api.watch("getHyperMemory", options);
    api.set("getHyperMemory", options, row);
  }
  for (const [cursor, row] of [["first", lesson], ["next", other]] as const) {
    const options = { query: { cursor } };
    api.watch("listHyperMemories", options);
    api.set("listHyperMemories", options, { items: [row] });
  }
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("hyper.task.changed", { objective_id: "cargo", task_id: "ferry", version: 2 }));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op, opts]) => [op, opts?.path?.memory_id ?? opts?.query?.cursor]).sort())
    .toEqual([["getHyperMemory", "lesson"], ["listHyperMemories", "first"]]);
  queue.dispose();
});

it("refreshes the current decision list and only the newly recorded decision histories once", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const objective_id of ["ledger", "other"]) {
    for (const decision_id of ["", "plan", "review", "older"]) {
      for (const cursor of ["", "previous-page"]) {
        api.watch("getHyperObjectiveContext", {
          path: { objective_id }, query: { ...(decision_id && { decision_id }), ...(cursor && { cursor }) },
        });
      }
    }
  }
  const read = vi.spyOn(api, "read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  for (const decision_id of ["review", "plan", "plan"]) {
    queue.accept(event("hyper.context.recorded", { objective_id: "ledger", decision_id, context_epoch: 2 }));
  }
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([, opts]) =>
    [opts?.path?.objective_id, opts?.query?.decision_id ?? "", opts?.query?.cursor ?? ""])).toEqual([
    ["ledger", "", ""], ["ledger", "plan", ""], ["ledger", "review", ""],
  ]);
  queue.dispose();
});

it("refreshes only displayed analyses and history pages that cite the changed work item", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const task of ["east", "west"]) {
    const inquiry = {status:"answered",sources:[{task_id:task}]};
    const page = {path:{objective_id:"goal"},query:{cursor:task}};
    const review = {path:{objective_id:"goal",review_id:task}};
    api.watch("listHyperObjectiveInputs",page);
    api.set("listHyperObjectiveInputs",page,{items:[{inquiry}]});
    api.watch("getHyperReportReview",review);
    api.set("getHyperReportReview",review,inquiry);
  }
  const read = vi.spyOn(api,"read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("hyper.task.changed",{objective_id:"goal",task_id:"west",run_status:"succeeded"}));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op,opts]) => [op,opts?.query?.cursor || opts?.path?.review_id]).sort())
    .toEqual([["getHyperReportReview","west"],["listHyperObjectiveInputs","west"]]);
  queue.dispose();
});

it("discards a workspace report and its analysis when the last reader leaves", () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const op of ["listHyperTaskReports","getHyperReportReview"] as const) {
    const options: RequestOptions = op === "listHyperTaskReports"
      ? {path:{task_id:"work"}} : {path:{objective_id:"goal",review_id:"r"}};
    const first = api.watch(op,options);
    const last = api.watch(op,options);
    api.set(op,options,{summary:"A source that can be withdrawn."});
    first();
    expect(api.snapshot(api.key(op,options)).data).toBeDefined();
    last();
    expect(api.snapshot(api.key(op,options)).data).toBeUndefined();
  }
});

it("refreshes the reporting workspace and active searches without reloading the whole directory", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  for (const workspace_id of ["east","west"])
    for (const op of ["listHyperWorkspaceActivity", "getHyperWorkspaceProfile"] as const)
      api.watch(op,{path:{workspace_id}});
  api.watch("listHyperWorkspaces",{});
  api.watch("listHyperWorkspaces",{query:{query:"refunds"}});
  const read = vi.spyOn(api,"read").mockResolvedValue({});
  const queue = new EventRefresh(api);
  queue.accept(event("hyper.task.changed",{objective_id:"goal",task_id:"held",run_status:"running"}));
  vi.advanceTimersByTime(250);
  expect(read).not.toHaveBeenCalled();
  queue.accept(event("hyper.task.changed",{objective_id:"goal",task_id:"held",workspace_id:"west",run_status:"succeeded"}));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op,opts])=>[op,opts?.path?.workspace_id || opts?.query?.query]).sort())
    .toEqual([["getHyperWorkspaceProfile","west"],["listHyperWorkspaceActivity","west"],["listHyperWorkspaces","refunds"]]);
  read.mockClear();
  queue.accept(event("configuration.changed",{resource_kind:"workspace_profile",resource_id:"west",version:4}));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op,opts])=>[op,opts?.path?.workspace_id]))
    .toEqual([["getHyperWorkspaceProfile","west"]]);
  read.mockClear();
  queue.accept(event("configuration.changed",{resource_kind:"workspace_profile_checks",resource_id:"hyperagent",
    workspace_ids:["west","unobserved"],version:1}));
  vi.advanceTimersByTime(250);
  expect(read.mock.calls.map(([op,opts])=>[op,opts?.path?.workspace_id]))
    .toEqual([["getHyperWorkspaceProfile","west"]]);
  queue.dispose();
});

import { afterEach, expect, it, vi } from "vitest";
import { EventRefresh } from "../src/state/event-refresh";
import { CoreApi } from "../src/state/api";
import type { ServiceEvent } from "../src/bridge/protocol";
afterEach(() => vi.useRealTimers());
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
it.each(["run.finished", "recovery.required"])(
  "refreshes child outcomes when the parent reports %s",
  (type) => {
    vi.useFakeTimers();
    const api = new CoreApi();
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
  const api = new CoreApi();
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
  const api = new CoreApi();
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
  const api = new CoreApi();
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
  const api = new CoreApi();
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

it("refreshes an active work item and its filtered queue without loading its neighbours", () => {
  vi.useFakeTimers();
  const api = new CoreApi();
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

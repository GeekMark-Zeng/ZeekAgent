import { request as sendServiceRequest } from "../../packages/desktop-bridge/channel-client";
import { afterEach, expect, it, vi } from "vitest";
const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
import { CoreApi } from "../../packages/client-core/api";

afterEach(() => {
  bridge.request.mockReset();
});

it("uses the live run status across inventory refreshes and verifies it again after a stream gap", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  let fetches = 0;
  bridge.request.mockImplementation(async op => {
    if (op === "listSessions") return { data: { items: [{ id: "ledger", active_run_id: "work" }] } };
    fetches += 1;
    return { data: { id: "work", session_id: "ledger", status: "paused", version: 7, generation: 1 } };
  });
  api.sessionActivity.accept({
    event_id: "latest", sequence: 12, timestamp: "2026-11-24T08:00:00Z", type: "run.status",
    session_id: "ledger", run_id: "work", generation: 1, payload: { status: "running", version: 6 },
  });
  await api.read("listSessions");
  await api.read("listSessions", { query: { workspace_id: "harbor" } });
  expect(fetches).toBe(0);
  expect(api.sessionActivity.snapshot("ledger")?.status).toBe("running");
  api.sessionActivity.resetStream();
  await api.read("listSessions", {}, true);
  await vi.waitFor(() => expect(api.sessionActivity.snapshot("ledger")?.status).toBe("paused"));
  expect(fetches).toBe(1);
});

it("reconciles a session that finishes before its first status probe returns", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  let active = true,
    probes = 0;
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "listSessions")
      return {
        data: {
          items: [{ id: "session", active_run_id: active ? "run" : null }],
        },
      };
    const version = ++probes;
    if (version === 1) await pending;
    return {
      data: {
        id: "run",
        session_id: "session",
        version,
        status: version === 1 ? "running" : "succeeded",
      },
    };
  });
  await api.read("listSessions");
  const firstProbe = api.read("getRun", { path: { run_id: "run" } });
  try {
    active = false;
    await api.read("listSessions", { query: { workspace_id: "workspace" } });
  } finally {
    release();
  }
  await firstProbe;
  expect(probes).toBe(2);
  await vi.waitFor(() =>
    expect(api.sessionActivity.snapshot("session")).toMatchObject({
      status: "succeeded",
      unread: true,
    }),
  );
});

it.each([
  { scenario: "still active", active: true, expectedReads: 1 },
  { scenario: "no longer active", active: false, expectedReads: 2 },
])(
  "reconciles pending status requests when listed sessions are $scenario",
  async ({ active, expectedReads }) => {
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const sessions = Array.from({ length: 6 }, (_, index) => ({
      id: `session-${index}`,
      runId: `run-${index}`,
    }));
    let release!: () => void;
    const pending = new Promise<void>((resolve) => {
      release = resolve;
    });
    const reads = new Map<string, number>();
    for (const session of sessions)
      api.sessionActivity.observe({
        id: session.runId,
        session_id: session.id,
        status: "running",
        version: 1,
      });
    bridge.request.mockImplementation(async (operation, options) => {
      if (operation === "listSessions") {
        return {
          data: {
            items: sessions.map(({ id, runId }) => ({
              id,
              active_run_id: active ? runId : null,
            })),
          },
        };
      }
      const session = sessions.find((s) => s.runId === options.path.run_id)!;
      const version = (reads.get(session.runId) ?? 0) + 1;
      reads.set(session.runId, version);
      if (version === 1) await pending;
      const status = version === 1 || active ? "running" : "succeeded";
      return {
        data: { id: session.runId, session_id: session.id, version, status },
      };
    });
    const probes = sessions.map((s) =>
      api.read("getRun", { path: { run_id: s.runId } }),
    );
    try {
      await api.read("listSessions");
    } finally {
      release();
    }
    await Promise.all(probes);
    await vi.waitFor(() => {
      for (const session of sessions) {
        expect(api.sessionActivity.snapshot(session.id)).toMatchObject({
          status: active ? "running" : "succeeded",
          unread: !active,
        });
      }
    });
    expect([...reads.values()]).toEqual(sessions.map(() => expectedReads));
  },
);

it("invalidates inactive scope variants without reading them and refreshes an active variant once", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const project = { query: { workspace_id: "project-a" } };
  api.set("listProviders", {}, { items: [{ id: "old-user" }] });
  api.set("listProviders", project, { items: [{ id: "old-project" }] });
  api.set("listWorkspaces", {}, { items: [{ id: "project-a" }] });
  const unwatch = api.watch("listProviders", project);
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { items: [{ id: "moved" }] },
  });
  api.invalidateOperation("listProviders");
  await api.read("listProviders", project);
  expect(bridge.request).toHaveBeenCalledExactlyOnceWith(
    "listProviders",
    project,
  );
  expect(api.snapshot(api.key("listProviders")).loaded).toBe(false);
  expect(api.snapshot(api.key("listProviders", project)).data).toEqual({
    items: [{ id: "moved" }],
  });
  expect(api.snapshot(api.key("listWorkspaces")).loaded).toBe(true);
  unwatch();
});

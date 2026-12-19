import { request as sendServiceRequest } from "../../packages/desktop-bridge/channel-client";
import { beforeEach, describe, expect, it, vi } from "vitest";
const transport = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => transport);
import { CoreApi } from "../../packages/client-core/api";
import { EventRefresh } from "../../packages/client-core/events/event-refresh";
import { ServiceError } from "../../packages/client-sdk/protocol";
import {
  validateBody,
  editableValues,
  getOperation,
  defaultValue,
} from "../../packages/client-core/settings/schema-tools";
import { schemas } from "../../packages/client-sdk/generated/schemas";
const response = (data: unknown) => ({
  status: 200,
  headers: { etag: '"1"' },
  data,
});
beforeEach(() => {
  transport.request.mockReset();
});
describe("CoreService resource cache", () => {
  it("restores the visible depth atomically when an older directory cursor expires", async () => {
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const items = Array.from({ length: 250 }, (_, n) => ({ id: "s" + n }));
    const initial = { items, snapshot_cursor: "old", next_cursor: "old-end" };
    api.set("listSessions", {}, initial);
    const key = api.key("listSessions");
    const sizes: number[] = [];
    const unwatch = api.subscribeQuery(key, () => {
      sizes.push((api.snapshot(key).data as typeof initial).items.length);
    });
    transport.request.mockRejectedValueOnce(new ServiceError({
      code: "snapshot_expired", status: 410, message: "Expired", retryable: true,
    }));
    for (let start = 0; start < items.length; start += 50)
      transport.request.mockResolvedValueOnce(response({
        items: items.slice(start, start + 50), snapshot_cursor: "current", next_cursor: String(start + 50),
      }));
    transport.request.mockResolvedValueOnce(response({
      items: [{ id: "new" }], snapshot_cursor: "current", next_cursor: null,
    }));
    await api.appendDirectoryPage("listSessions");
    unwatch();
    expect(sizes).toEqual([251]);
    expect(transport.request).toHaveBeenLastCalledWith("listSessions", {
      query: { cursor: "250", snapshot_cursor: "current" },
    });
  });

  it("shares a pending directory page across subscribers and rejects overlapping items", async () => {
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const initial = { items: [{ id: "w1" }], snapshot_cursor: "same", next_cursor: "2" };
    api.set("listWorkspaces", {}, initial);
    transport.request.mockResolvedValueOnce(response({ ...initial, next_cursor: "3" }));
    const a = api.appendDirectoryPage("listWorkspaces");
    const b = api.appendDirectoryPage("listWorkspaces");
    expect(transport.request).toHaveBeenCalledTimes(1);
    expect((await Promise.allSettled([a, b])).map(r => r.status)).toEqual(["rejected", "rejected"]);
    expect(api.snapshot(api.key("listWorkspaces")).data).toBe(initial);
  });

  it.each([
    ["covered", "first", 42, 1],
    ["ahead", "first", 43, 2],
    ["restored", "other", 1, 2],
    ["legacy", undefined, 10, 2],
  ] as const)("reconciles a %s notice arriving during the foreground read", async (_, epoch, sequence, reads) => {
    vi.useFakeTimers();
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const refresh = new EventRefresh(api);
    try {
      const options = { query: { conversation_id: "chat", include_event_position: true } };
      api.watch("listHyperNotifications", options);
      let respond!: (value: unknown) => void;
      const current = { items: [{ id: "new" }], event_position: { database_epoch: "first", sequence: 42 } };
      transport.request.mockResolvedValue(response(current)).mockImplementationOnce(() =>
        new Promise(resolve => { respond = resolve; }));
      const pending = api.read("listHyperNotifications", options);
      const event = {
        type: "hyper.notification.published", sequence, timestamp: "", event_id: "notice",
        payload: { objective_id: "order", notification_id: "new", database_epoch: epoch },
      };
      refresh.accept(event);
      vi.advanceTimersByTime(40);
      respond(response(current));
      await pending;
      expect(transport.request).toHaveBeenCalledTimes(reads);
      if (reads === 1) {
        refresh.accept({ ...event, sequence: 41, event_id: "older" });
        vi.advanceTimersByTime(40);
        expect(transport.request).toHaveBeenCalledTimes(1);
        refresh.accept({ ...event, sequence: 44, event_id: "newer" });
        vi.advanceTimersByTime(40);
        expect(transport.request).toHaveBeenCalledTimes(2);
      }
    } finally {
      refresh.dispose();
      vi.useRealTimers();
    }
  });

  it.each(["watch", "listener"])("releases the last message body when the %s leaves first", async (first) => {
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const options = { path: { message_id: "pinned" } };
    const key = api.key("getMessage", options);
    const unwatch = api.watch("getMessage", options);
    const release = api.subscribeQuery(key, vi.fn());
    const message = { id: "pinned", session_id: "first", content_blocks: [{ type: "text", text: "Original" }] };
    api.set("getMessage", options, message);
    const [early, last] = first === "watch" ? [unwatch, release] : [release, unwatch];
    early();
    expect(api.snapshot(key).data).toEqual(message);
    let finish!: (value: unknown) => void;
    transport.request.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const late = api.read("getMessage", options, true);
    last();
    expect(api.snapshot(key).data).toBeUndefined();
    finish(response(message));
    await late;
    expect(api.snapshot(key).data).toBeUndefined();
  });

  it("notifies only observers of the changed query while retaining connection reset notifications", () => {
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const first = { path: { session_id: "billing" } };
    const second = { path: { session_id: "audit" } };
    const billing = vi.fn(), audit = vi.fn(), global = vi.fn();
    const release = api.subscribeQuery(api.key("getSession", first), billing);
    api.subscribeQuery(api.key("getSession", second), audit);
    api.subscribe(global);
    api.set("getSession", first, { version: 1 });
    api.evict("getSession", first);
    expect(billing).toHaveBeenCalledTimes(2);
    expect(audit).not.toHaveBeenCalled();
    release();
    api.set("getSession", second, { version: 1 });
    api.clear();
    expect(billing).toHaveBeenCalledTimes(2);
    expect(audit).toHaveBeenCalledTimes(2);
    expect(global).toHaveBeenCalledTimes(4);
  });

  it.each([
    { database_epoch: "current", version: 4 },
    { database_epoch: "restored", version: 1 },
  ])("keeps the newer workspace policy when an earlier pause arrives late (%j)", async (newer) => {
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const path = { workspace_id: "ledger" };
    const original = { workspace_id: "ledger", database_epoch: "current", version: 2, intake: "inherit" };
    api.set("getHyperWorkspacePolicy", { path }, original);
    let finish!: (value: unknown) => void;
    transport.request.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    const pause = api.mutate("updateHyperWorkspacePolicy", {
      path, body: { database_epoch: "current", intake: "paused" },
      headers: { "If-Match": '"2"', "Idempotency-Key": "pause-ledger" },
    });
    const latest = { ...original, ...newer };
    api.set("getHyperWorkspacePolicy", { path }, latest);
    finish(response({ ...original, version: 3, intake: "paused" }));
    await pause;
    expect(api.snapshot(api.key("getHyperWorkspacePolicy", { path })).data).toEqual(latest);
  });
  it.each([403, 409])("cannot redisplay a rejected operation while retrying its exact source (%i)", async (status) => {
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const options = {
      path: { session_id: "desk", run_id: "packing", operation_id: "browser" },
      query: { version: 3, generation: 1, database_epoch: "original", action_digest: "frozen" },
    };
    const key = api.key("getRunUnknownOperation", options);
    api.set("getRunUnknownOperation", options, { id: "browser", status: "unknown" });
    const conflict = new ServiceError({ code: "source_unavailable", status, message: "Source changed", retryable: false });
    let finish!: (value: unknown) => void;
    transport.request.mockRejectedValueOnce(conflict).mockImplementationOnce(
      () => new Promise((resolve) => { finish = resolve; }),
    );
    await expect(api.read("getRunUnknownOperation", options, true)).rejects.toBe(conflict);
    const retry = api.read("getRunUnknownOperation", options, true);
    const duringRetry = api.snapshot(key);
    finish(response({ id: "browser", status: "unknown" }));
    await retry;
    expect(duringRetry.loading).toBe(true);
    expect(duringRetry.data).toBeUndefined();
    expect(api.snapshot(key).data).toEqual({ id: "browser", status: "unknown" });
  });
  it("refreshes a local run resolution without reloading unrelated open resources", async () => {
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    for (const operation_id of ["reviewed", "other"]) {
      api.watch("getOperation", { path: { operation_id } });
    }
    for (const run_id of ["packing", "billing"]) {
      api.watch("listRunUnknownOperations", { path: { session_id: "desk", run_id } });
    }
    api.watch("listHyperObjectives");
    transport.request.mockImplementation(async (operation) => response(
      operation === "resolveOperation" ? { id: "reviewed", run_id: "packing", status: "failed" } : {},
    ));
    await api.mutate("resolveOperation", { path: { operation_id: "reviewed" } });
    const reads = transport.request.mock.calls.slice(1).map(([name, options]) => [name, options.path]);
    expect(reads.sort()).toEqual([
      ["getOperation", { operation_id: "reviewed" }],
      ["listRunUnknownOperations", { session_id: "desk", run_id: "packing" }],
    ].sort());
  });
  it("does not restore an evicted query when its in-flight response arrives", async () => {
    let finish!: (value: unknown) => void;
    transport.request.mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const options = { path: { session_id: "s1" }, query: { after_version: 1 } };
    const pending = api.read("listSessionContexts", options);
    api.evict("listSessionContexts", options);
    finish(response({ items: [{ id: "old" }] }));
    await pending;
    expect(
      api.snapshot(api.key("listSessionContexts", options)).data,
    ).toBeUndefined();
  });
  it("keeps a cached query while another component still watches it", () => {
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const options = { path: { session_id: "s1" } };
    api.set("getSession", options, { id: "s1" });
    const unwatch = api.watch("getSession", options);
    api.evict("getSession", options);
    expect(api.snapshot(api.key("getSession", options)).data).toEqual({
      id: "s1",
    });
    unwatch();
    api.evict("getSession", options);
    expect(api.snapshot(api.key("getSession", options)).data).toBeUndefined();
  });
  it.each(["old first", "new first"])(
    "loads a fresh value after eviction while the old request is pending (%s)",
    async (order) => {
      const requests: ((value: unknown) => void)[] = [];
      transport.request.mockImplementation(
        () => new Promise((resolve) => requests.push(resolve)),
      );
      const api = new CoreApi((...args) => sendServiceRequest(...args));
      const options = { path: { session_id: "s1" } };
      const oldRead = api.read("getSession", options);
      api.evict("getSession", options);
      const freshRead = api.read("getSession", options);
      expect(requests).toHaveLength(2);
      if (order === "old first") {
        requests[0](response({ version: 1 }));
        await oldRead;
        const sameRead = api.read("getSession", options);
        expect(requests).toHaveLength(2);
        requests[1](response({ version: 2 }));
        await expect(sameRead).resolves.toEqual({ version: 2 });
      } else {
        requests[1](response({ version: 2 }));
        await freshRead;
        requests[0](response({ version: 1 }));
        await oldRead;
      }
      await expect(freshRead).resolves.toEqual({ version: 2 });
      expect(api.snapshot(api.key("getSession", options)).data).toEqual({
        version: 2,
      });
    },
  );
  it("does not deliver a previous connection mutation into the new service UI", async () => {
    let complete!: (value: unknown) => void;
    transport.request.mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const pending = api.mutate("createSessionFromMessage", {
      body: {
        workspace_id: null,
        execution_mode: "trusted_local",
        input: { content_blocks: [{ type: "text", text: "Old service" }] },
      },
    });
    api.clear();
    complete(response({ id: "old-session" }));
    await expect(pending).rejects.toThrow("connection changed");
  });
  it("does not poll completed one-off reads when unrelated events arrive", async () => {
    transport.request.mockResolvedValue(response({ id: "artifact" }));
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    await api.read("getArtifact", { path: { artifact_id: "artifact" } });
    api.refresh();
    expect(transport.request).toHaveBeenCalledTimes(1);
  });
  it("does not reuse an old ETag when a mutation replaces the cached resource", async () => {
    transport.request.mockResolvedValue(response({ id: "s1", version: 1 }));
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const options = { path: { session_id: "s1" } };
    await api.read("getSession", options);
    api.set("getSession", options, { id: "s1", version: 2 });
    expect(
      api.snapshot(api.key("getSession", options)).response,
    ).toBeUndefined();
  });
  it("keeps an accepted mutation when an older read finishes late", async () => {
    let complete!: (value: unknown) => void;
    transport.request.mockReturnValue(
      new Promise((resolve) => {
        complete = resolve;
      }),
    );
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const options = { path: { session_id: "s1" } };
    const pending = api.read("getSession", options);
    api.set("getSession", options, { id: "s1", version: 2 });
    complete(response({ id: "s1", version: 1 }));
    await pending;
    expect(api.snapshot(api.key("getSession", options)).data).toEqual({
      id: "s1",
      version: 2,
    });
  });
  it("holds filters and snapshot identity across frozen list pages", async () => {
    transport.request
      .mockResolvedValueOnce(
        response({
          items: [{ id: "s1" }],
          next_cursor: "page-2",
          snapshot_cursor: "snapshot-1",
        }),
      )
      .mockResolvedValueOnce(
        response({
          items: [{ id: "s2" }],
          next_cursor: null,
          snapshot_cursor: "snapshot-1",
        }),
      );
    const rows = await new CoreApi((...args) => sendServiceRequest(...args)).list("listSessions", {
      query: { workspace_id: "w1", archived: false },
    });
    expect(rows.map((row) => row.id)).toEqual(["s1", "s2"]);
    expect(transport.request.mock.calls[1]).toEqual([
      "listSessions",
      {
        query: {
          workspace_id: "w1",
          archived: false,
          cursor: "page-2",
          snapshot_cursor: "snapshot-1",
        },
      },
    ]);
  });
  it("does not return or cache a resource read from a previous connection", async () => {
    let complete!: (value: unknown) => void;
    transport.request.mockReturnValue(
      new Promise((resolve) => {
        complete = resolve;
      }),
    );
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    const pending = api.read("listSessions");
    api.clear();
    complete(response({ items: [{ id: "old-service" }] }));
    await expect(pending).rejects.toThrow(/connection changed/i);
    expect(api.snapshot(api.key("listSessions"))).toEqual({
      loading: false,
      loaded: false,
    });
  });
  it("shares concurrent reads of one resource", async () => {
    transport.request.mockResolvedValue(
      response({ id: "s1", title: "Current" }),
    );
    const api = new CoreApi((...args) => sendServiceRequest(...args));
    await Promise.all([
      api.read("getSession", { path: { session_id: "s1" } }),
      api.read("getSession", { path: { session_id: "s1" } }),
    ]);
    expect(transport.request).toHaveBeenCalledTimes(1);
    expect(
      api.snapshot(api.key("getSession", { path: { session_id: "s1" } })).data,
    ).toEqual({ id: "s1", title: "Current" });
  });
  it("refuses external snapshot links", async () => {
    await expect(
      new CoreApi((...args) => sendServiceRequest(...args)).follow("https://example.com/api/v1/sessions"),
    ).rejects.toThrow("CoreService API");
    expect(transport.request).not.toHaveBeenCalled();
  });
});
describe("Service schema editing", () => {
  it("validates request bodies without runtime code generation", () => {
    const dynamic = vi.spyOn(globalThis, "Function").mockImplementation(() => {
      throw new Error("CSP blocks dynamic code");
    });
    try {
      expect(validateBody("patchSession", { title: "Updated" })).toEqual([]);
    } finally {
      dynamic.mockRestore();
    }
  });
  it("retains object properties alongside conditional allOf constraints", () => {
    expect(defaultValue(schemas.WriteScope)).toEqual({ scope: "user" });
  });
  it("rejects incomplete provider models before submission", () => {
    expect(
      validateBody("createProvider", {
        definition: {
          name: "Local",
          protocol: "openai_chat",
          base_url: "http://127.0.0.1:9000",
          model_profiles: [{ name: "custom" }],
        },
        write_scope: { kind: "user" },
      }).length,
    ).toBeGreaterThan(0);
  });
  it("preserves independent model definitions while excluding resource metadata", () => {
    const definition = {
      name: "Local",
      protocol: "openai_chat",
      base_url: "http://127.0.0.1:9000",
      model_profiles: [
        { name: "first", context_window_tokens: 9000, max_output_tokens: 1000 },
        {
          name: "second",
          context_window_tokens: 34000,
          max_output_tokens: 2000,
        },
      ],
    };
    expect(
      editableValues(getOperation("patchProvider").body, {
        id: "p1",
        version: 7,
        definition,
        enabled: true,
      }),
    ).toEqual({ definition, enabled: true });
  });
});

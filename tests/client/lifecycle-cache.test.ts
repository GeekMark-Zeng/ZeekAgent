import { request as sendServiceRequest } from "../../packages/desktop-bridge/channel-client";
import { beforeEach, expect, it, vi } from "vitest";
import { request } from "../../packages/desktop-bridge/channel-client";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { CoreApi } from "../../packages/client-core/api";
import { EventRefresh } from "../../packages/client-core/events/event-refresh";
import { DraftSessionCreation } from "../../packages/client-core/conversation/draft-session";
import { loadRunSnapshot } from "../../packages/client-core/runs/run-snapshot";
vi.mock("../../packages/desktop-bridge/channel-client", () => ({ request: vi.fn() }));
beforeEach(() => vi.resetAllMocks());
const ok = (data: unknown, status = 200) => ({ status, headers: {}, data });
const expired = () =>
  new ServiceError({
    code: "snapshot_expired",
    status: 410,
    message: "Expired",
    retryable: false,
  });

it("restarts expired pagination without retaining rows from the deleted snapshot", async () => {
  vi.mocked(request)
    .mockResolvedValueOnce(
      ok({
        items: [{ id: "deleted" }],
        next_cursor: "old-page",
        snapshot_cursor: "old",
      }),
    )
    .mockRejectedValueOnce(expired())
    .mockResolvedValueOnce(
      ok({
        items: [{ id: "kept" }],
        next_cursor: null,
        snapshot_cursor: "new",
      }),
    );
  const rows = await new CoreApi((...args) => sendServiceRequest(...args)).list("listSessions", {
    query: { workspace_id: "w1", archived: false },
  });
  expect(rows).toEqual([{ id: "kept" }]);
  expect(vi.mocked(request).mock.calls[2][1]?.query).toEqual({
    workspace_id: "w1",
    archived: false,
  });
});

it("does not loop indefinitely when a replacement snapshot also expires", async () => {
  vi.mocked(request).mockRejectedValue(expired());
  await expect(new CoreApi((...args) => sendServiceRequest(...args)).list("listSessions")).rejects.toMatchObject({
    detail: { status: 410 },
  });
  expect(request).toHaveBeenCalledTimes(2);
});

it("clears cached private resources after deletion without adding a cleanup activity", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { id: "s1", title: "Private" },
  );
  api.set(
    "listMessages",
    { path: { session_id: "s1" } },
    { items: [{ id: "secret" }] },
  );
  vi.mocked(request).mockResolvedValue(
    ok({ job_id: "cleanup", status: "queued", version: 1 }, 202),
  );
  await api.mutate("deleteSession", {
    path: { session_id: "s1" },
    headers: { "If-Match": '"1"' },
  });
  expect(
    api.snapshot(api.key("getSession", { path: { session_id: "s1" } })).data,
  ).toBeUndefined();
  expect(
    api.snapshot(api.key("listMessages", { path: { session_id: "s1" } })).data,
  ).toBeUndefined();
  expect(api.jobs.snapshot()).toEqual([]);
  await api.observeJobEvent({
    job_id: "cleanup",
    status: "running",
    version: 2,
  });
  expect(api.jobs.snapshot()).toEqual([]);
  expect(request).toHaveBeenCalledTimes(1);
});

it("resolves an untyped cleanup event once without exposing it after reconnecting", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  vi.mocked(request).mockResolvedValue(
    ok({
      id: "cleanup",
      kind: "session_delete",
      attempts: 1,
      status: "running",
      version: 2,
    }),
  );
  await api.observeJobEvent({
    job_id: "cleanup",
    status: "running",
    version: 2,
  });
  await api.observeJobEvent({
    job_id: "cleanup",
    status: "succeeded",
    version: 3,
  });
  expect(api.jobs.snapshot()).toEqual([]);
  expect(request).toHaveBeenCalledExactlyOnceWith("getJob", {
    path: { job_id: "cleanup" },
  });
});

it("tracks identified job events without reading full records or exposing internal cleanup", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  vi.mocked(request).mockResolvedValue(ok({}));
  await api.observeJobEvent({ job_id: "copy", kind: "working_copy", attempts: 1, version: 3, status: "succeeded" });
  await api.observeJobEvent({ job_id: "copy", kind: "working_copy", attempts: 0, version: 1, status: "queued" });
  await api.observeJobEvent({ job_id: "cleanup", kind: "session_delete", attempts: 1, version: 2, status: "running" });
  expect(api.jobs.snapshot()).toEqual([
    expect.objectContaining({ id: "copy", kind: "working_copy", status: "succeeded", version: 3 }),
  ]);
  expect(request).not.toHaveBeenCalled();
});

it("refreshes the prepared working copy and its job without rereading other sessions or jobs", () => {
  vi.useFakeTimers();
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const queue = new EventRefresh(api);
  try {
    api.watch("listSessions");
    api.watch("getSession", { path: { session_id: "archive" } });
    for (const id of ["ready", "other"]) {
      api.watch("getWorkingCopy", { path: { copy_id: id } });
      api.watch("getJob", { path: { job_id: "job-" + id } });
    }
    const read = vi.spyOn(api, "read").mockResolvedValue({});
    queue.accept({
      event_id: "done", type: "job.status", sequence: 42, session_id: "current", timestamp: "",
      payload: { kind: "working_copy", job_id: "job-ready", working_copy_id: "ready", status: "succeeded" },
    });
    vi.advanceTimersByTime(250);
    expect(read.mock.calls.map(([op, opts]) => [op, opts?.path]).sort()).toEqual([
      ["getJob", { job_id: "job-ready" }], ["getWorkingCopy", { copy_id: "ready" }],
    ]);
  } finally {
    queue.dispose();
    vi.useRealTimers();
  }
});

it("preserves ordinary job status updates after resolving their kind", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  vi.mocked(request).mockResolvedValue(
    ok({
      id: "export",
      kind: "export",
      attempts: 1,
      status: "running",
      version: 2,
    }),
  );
  await api.observeJobEvent({
    job_id: "export",
    status: "succeeded",
    version: 3,
  });
  expect(api.jobs.snapshot()).toEqual([
    expect.objectContaining({
      id: "export",
      kind: "export",
      status: "succeeded",
      version: 3,
    }),
  ]);
});

it("discards job metadata and its pending event after switching services", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  let complete!: (value: ReturnType<typeof ok>) => void;
  vi.mocked(request).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  const pending = api.observeJobEvent({
    job_id: "old-export",
    status: "running",
    version: 2,
  });
  api.clear();
  complete(
    ok({
      id: "old-export",
      kind: "export",
      attempts: 1,
      status: "running",
      version: 2,
    }),
  );
  await pending;
  expect(api.jobs.snapshot()).toEqual([]);
});

it("removes stale content when a resource is deleted in another client", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args)),
    options = { path: { session_id: "s1" } };
  api.set("getSession", options, { id: "s1", title: "Private" });
  vi.mocked(request).mockRejectedValue(
    new ServiceError({
      code: "resource_not_found",
      status: 404,
      message: "Deleted",
      retryable: false,
    }),
  );
  await expect(api.read("getSession", options, true)).rejects.toThrow(
    "Deleted",
  );
  expect(api.snapshot(api.key("getSession", options)).data).toBeUndefined();
});

it("does not recreate a deleted session with a new key after a retired creation replay", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args)),
    creation = new DraftSessionCreation();
  const gone = new ServiceError({
    code: "resource_not_found",
    status: 410,
    message: "Deleted",
    retryable: false,
  });
  vi.spyOn(api, "mutate").mockRejectedValue(gone);
  const input = {
    content_blocks: [{ type: "text", text: "Original message" }],
  };
  await expect(creation.ensure(api, {}, input)).rejects.toBe(gone);
  await expect(creation.ensure(api, {}, input)).rejects.toBe(gone);
  expect(api.mutate).toHaveBeenCalledTimes(1);
});

it("reloads the whole run snapshot when a continuation expires", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  vi.mocked(request)
    .mockResolvedValueOnce(
      ok({
        messages: [{ id: "stale" }],
        page_links: { messages: "/api/v1/sessions/s/messages?cursor=old" },
      }),
    )
    .mockResolvedValueOnce(
      ok({
        messages: [{ id: "current" }],
        page_links: {},
        snapshot_cursor: "fresh",
      }),
    );
  vi.spyOn(api, "follow").mockRejectedValueOnce(expired());
  expect(await loadRunSnapshot(api, "run")).toMatchObject({
    messages: [{ id: "current" }],
    snapshot_cursor: "fresh",
  });
});

it("does not let a list response started before deletion repopulate the sidebar", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  let complete!: (value: ReturnType<typeof ok>) => void;
  vi.mocked(request)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    )
    .mockResolvedValueOnce(ok(null, 204));
  const list = api.list("listWorkspaces");
  await api.mutate("deleteWorkspace");
  complete(ok({ items: [{ id: "removed" }] }));
  await expect(list).rejects.toThrow("resource list changed");
});

it("publishes session deletion atomically without replaying inactive entries to every observer", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const resources = Array.from({ length: 500 }, (_, index) => ({ path: { message_id: "message-" + index } }));
  for (const options of resources) api.set("getMessage", options, { text: "Private" });
  const last = api.key("getMessage", resources[resources.length - 1]);
  const states: unknown[] = [];
  api.subscribe(() => states.push(api.snapshot(last).data));
  vi.mocked(request).mockResolvedValue(ok(null, 204));
  await api.mutate("deleteSession", { path: { session_id: "s1" } });
  expect(states.length).toBe(1);
  expect(states[0]).toBeUndefined();
  expect(request).toHaveBeenCalledTimes(1);
});

it("rejects a private read overtaken by deletion and immediately refreshes an active inventory", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  let complete!: (value: ReturnType<typeof ok>) => void;
  vi.mocked(request)
    .mockImplementationOnce(() => new Promise(resolve => { complete = resolve; }))
    .mockResolvedValueOnce(ok(null, 204))
    .mockResolvedValueOnce(ok({ items: [{ id: "kept" }] }));
  const stop = api.watch("listSessions");
  const obsolete = api.read("listSessions");
  await api.mutate("deleteWorkspace");
  const beforeCompletion = vi.mocked(request).mock.calls.length;
  complete(ok({ items: [{ id: "deleted" }] }));
  await expect(obsolete).rejects.toThrow(/resource list changed/);
  expect(beforeCompletion).toBe(3);
  await expect(api.read("listSessions")).resolves.toEqual({ items: [{ id: "kept" }] });
  expect(request).toHaveBeenCalledTimes(3);
  stop();
});

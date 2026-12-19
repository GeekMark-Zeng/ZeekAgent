import { request as sendServiceRequest } from "../../packages/desktop-bridge/channel-client";
import { afterEach, expect, it, vi } from "vitest";
import { CoreApi } from "../../packages/client-core/api";
import { EventRefresh } from "../../packages/client-core/events/event-refresh";
import type { ServiceEvent } from "../../packages/client-sdk/protocol";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => vi.resetAllMocks());

it("marks hidden task changes stale only after their own committed file notification", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const options = { path: { session_id: "s1" }, query: { limit: 200 } };
  api.set("getSessionFileChanges", options, { run_id: "old", files: [] });
  const refresh = new EventRefresh(api);
  refresh.accept({
    type: "files.changed",
    session_id: "other",
    payload: {},
  } as ServiceEvent);
  expect(api.snapshot(api.key("getSessionFileChanges", options)).loaded).toBe(
    true,
  );
  refresh.accept({
    type: "files.changed",
    session_id: "s1",
    payload: {},
  } as ServiceEvent);
  await new Promise((resolve) => setTimeout(resolve, 300));
  expect(api.snapshot(api.key("getSessionFileChanges", options)).loaded).toBe(
    false,
  );
  expect(bridge.request).not.toHaveBeenCalled();
  bridge.request.mockResolvedValue({
    data: { run_id: "new", files: [{ path: "game.js" }] },
    headers: {},
    status: 200,
  });
  expect(await api.read("getSessionFileChanges", options)).toEqual({
    run_id: "new",
    files: [{ path: "game.js" }],
  });
  refresh.dispose();
});

it("invalidates only the selected task's changes on its confirmed file event", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const selected = { path: { run_id: "selected" }, query: { limit: 200 } };
  const other = { path: { run_id: "other" }, query: { limit: 200 } };
  api.set("getRunChanges", selected, { files: [] });
  api.set("getRunChanges", other, { files: [] });
  const refresh = new EventRefresh(api);
  refresh.accept({
    type: "files.changed",
    session_id: "s",
    run_id: "selected",
    payload: {},
  } as ServiceEvent);
  await new Promise((resolve) => setTimeout(resolve, 300));
  expect(api.snapshot(api.key("getRunChanges", selected)).loaded).toBe(false);
  expect(api.snapshot(api.key("getRunChanges", other)).loaded).toBe(true);
  expect(bridge.request).not.toHaveBeenCalled();
  refresh.dispose();
});

it("does not refresh file views for unrelated service refreshes", async () => {
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const options = { path: { workspace_id: "w1" }, query: { limit: 200 } };
  api.set("getWorkspaceGitChanges", options, { files: [] });
  const unwatch = api.watch("getWorkspaceGitChanges", options);
  api.refresh();
  await Promise.resolve();
  expect(bridge.request).not.toHaveBeenCalled();
  unwatch();
});

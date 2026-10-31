import { expect, it, vi } from "vitest";
const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
import { CoreApi } from "../src/state/api";

it("invalidates inactive scope variants without reading them and refreshes an active variant once", async () => {
  const api = new CoreApi();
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

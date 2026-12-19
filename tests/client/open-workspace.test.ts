import { request as sendServiceRequest } from "../../packages/desktop-bridge/channel-client";
import { afterEach, expect, it, vi } from "vitest";
import { chooseDirectory } from "../../packages/desktop-bridge/channel-client";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { CoreApi } from "../../packages/client-core/api";
import { openWorkspace } from "../../apps/studio/src/features/workspaces/open-workspace";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({ chooseDirectory: vi.fn() }));
afterEach(() => vi.restoreAllMocks());
function setup(path: string | null) {
  vi.mocked(chooseDirectory).mockResolvedValue(path);
  const api = new CoreApi((...args) => sendServiceRequest(...args));
  const list = vi.spyOn(api, "list").mockResolvedValue([]);
  const mutate = vi
    .spyOn(api, "mutate")
    .mockResolvedValue({
      status: 201,
      headers: {},
      data: { id: "ws_new", root_path: path },
    });
  return { api, list, mutate };
}
it("does not register or fetch anything when the directory picker is cancelled", async () => {
  const { api, list, mutate } = setup(null);
  expect(await openWorkspace(api, () => true)).toBeNull();
  expect(list).not.toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
});
it("reuses a registered Windows folder regardless of path case and separators", async () => {
  const { api, list, mutate } = setup("C:\\Projects\\Alpha\\");
  const existing = {
    id: "ws_alpha",
    name: "Alpha",
    root_path: "c:/projects/alpha",
  };
  list.mockResolvedValue([existing]);
  expect(await openWorkspace(api, () => true)).toEqual(existing);
  expect(list).toHaveBeenCalledWith("listWorkspaces");
  expect(mutate).not.toHaveBeenCalled();
});
it("registers the exact chosen path when it is a new workspace", async () => {
  const { api, mutate } = setup("C:\\Projects\\New Project");
  expect(await openWorkspace(api, () => true)).toMatchObject({ id: "ws_new" });
  expect(mutate).toHaveBeenCalledWith("createWorkspace", {
    body: { root_path: "C:\\Projects\\New Project" },
  });
});
it("keeps Unix folder names case sensitive", async () => {
  const { api, list, mutate } = setup("/projects/Alpha");
  list.mockResolvedValue([{ id: "ws_lower", root_path: "/projects/alpha" }]);
  expect(await openWorkspace(api, () => true)).toMatchObject({ id: "ws_new" });
  expect(mutate).toHaveBeenCalledWith("createWorkspace", {
    body: { root_path: "/projects/Alpha" },
  });
});
it("does not send a late folder selection to a changed connection", async () => {
  const { api, list, mutate } = setup("C:/Projects/Alpha");
  expect(await openWorkspace(api, () => false)).toBeNull();
  expect(list).not.toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
});
it("does not register after a connection change during workspace lookup", async () => {
  const { api, list, mutate } = setup("C:/Projects/Alpha");
  let current = true;
  list.mockImplementation(async () => {
    current = false;
    return [];
  });
  expect(await openWorkspace(api, () => current)).toBeNull();
  expect(mutate).not.toHaveBeenCalled();
});
it("reuses a workspace concurrently registered by another window", async () => {
  const { api, list, mutate } = setup("C:/Projects/Alpha");
  const existing = { id: "ws_race", root_path: "C:/Projects/Alpha" };
  list.mockResolvedValueOnce([]).mockResolvedValueOnce([existing]);
  mutate.mockRejectedValue(
    new ServiceError({
      code: "dependency_conflict",
      message: "Already registered",
      retryable: false,
      status: 409,
    }),
  );
  expect(await openWorkspace(api, () => true)).toEqual(existing);
  expect(mutate).toHaveBeenCalledTimes(1);
});
it("preserves a registration error instead of reporting success", async () => {
  const { api, mutate } = setup("C:/Projects/Alpha");
  mutate.mockRejectedValue(new Error("Folder is not accessible"));
  await expect(openWorkspace(api, () => true)).rejects.toThrow(
    "Folder is not accessible",
  );
});

// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { WorkspaceManager } from "../src/features/workspaces/WorkspaceManager";
import { PreferencesProvider } from "../src/preferences";
import { request } from "../src/bridge/channel-client";
import { ClientTestContext, clientContext } from "./client-test-context";
vi.mock("../src/bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  request: vi.fn(),
  desktopAvailable: () => false,
}));
beforeEach(() =>
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  ),
);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});
const workspace = {
  id: "w1",
  name: "Project",
  root_path: "C:/Projects/Project",
  version: 2,
};
function setup() {
  const context = clientContext();
  vi.mocked(request).mockImplementation(async (op, options) => ({
    status: 200,
    headers: {},
    data:
      op === "getWorkspace"
        ? { ...workspace, version: 9 }
        : op === "listSessions"
          ? {
              items: [
                {
                  id: "deleted-chat",
                  title: "Removed conversation",
                  deleted_at: "2026-09-19",
                  version: 5,
                },
              ],
            }
          : {
              items: [
                {
                  ...workspace,
                  archived: !!options?.query?.archived,
                  deleted_at: options?.query?.deleted ? "2026-09-19" : null,
                },
              ],
            },
  }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <WorkspaceManager />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}
it("archives and restores using only the archived patch and a fresh version", async () => {
  const context = setup();
  const mutate = vi
    .spyOn(context.api, "mutate")
    .mockResolvedValue({
      status: 200,
      headers: {},
      data: { ...workspace, version: 10, archived: true },
    });
  fireEvent.click(
    await screen.findByRole("button", { name: "Archive workspace" }),
  );
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith("patchWorkspace", {
      path: { workspace_id: "w1" },
      headers: { "If-Match": '"9"' },
      body: { archived: true },
    }),
  );
  fireEvent.click(screen.getByRole("tab", { name: "Archived" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "Restore workspace" }),
  );
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchWorkspace",
      expect.objectContaining({ body: { archived: false } }),
    ),
  );
});
it("opens a review dialog instead of deleting directly from a workspace row", async () => {
  const context = setup();
  fireEvent.click(
    await screen.findByRole("button", { name: "Delete workspace" }),
  );
  expect(context.openAction).toHaveBeenCalledWith({
    operation: "deleteWorkspace",
    options: { path: { workspace_id: "w1" } },
  });
  expect(
    vi
      .mocked(request)
      .mock.calls.some(([operation]) => operation === "deleteWorkspace"),
  ).toBe(false);
});
it("exposes cleanup of tombstones without offering restore or opening their chats", async () => {
  const context = setup();
  fireEvent.click(screen.getByRole("tab", { name: "Deleted workspaces" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "View deleted sessions" }),
  );
  const row = await screen.findByRole("group", {
    name: "Removed conversation",
  });
  fireEvent.click(
    within(row).getByRole("button", { name: "Clean up session" }),
  );
  expect(context.openAction).toHaveBeenCalledWith({
    operation: "deleteSession",
    options: { path: { session_id: "deleted-chat" } },
  });
  expect(context.selectSession).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "Restore session" })).toBeNull();
});

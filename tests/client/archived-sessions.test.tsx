// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { SettingsHarness } from "./helpers/settings-harness";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { request } from "../../packages/desktop-bridge/channel-client";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../../packages/desktop-bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  desktopAvailable: () => false,
  request: vi.fn(),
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
const archived = {
  id: "s2",
  title: "Archived review",
  workspace_id: "w2",
  archived: true,
  version: 2,
};
function setup() {
  const context = clientContext({ workspaceId: "w1" });
  context.api.set("getServiceSettings", {}, { version: 1 });
  context.api.set(
    "listWorkspaces",
    {},
    {
      items: [
        { id: "w1", name: "Current project" },
        { id: "w2", name: "Other project" },
      ],
    },
  );
  context.api.set(
    "listSessions",
    { query: {} },
    {
      items: [
        { ...archived, id: "s1", title: "Active work", archived: false },
        archived,
        {
          ...archived,
          id: "gone",
          title: "Deleted conversation",
          deleted_at: "2026-10-15",
        },
      ],
      next_cursor: "page2",
    },
  );
  vi.spyOn(context.api, "read").mockImplementation(
    async (op, options) =>
      context.api.snapshot(context.api.key(op, options)).data,
  );
  vi.mocked(request).mockResolvedValue({
    status: 200,
    headers: { etag: '"7"' },
    data: { ...archived, version: 7 },
  });
  const mutate = vi.spyOn(context.api, "mutate").mockResolvedValue({
    status: 200,
    headers: {},
    data: { ...archived, version: 8, archived: false },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <SettingsHarness theme="dark" setTheme={vi.fn()} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("tab", { name: "Archived sessions" }));
  return { context, mutate };
}

it("shows archived conversations across workspaces in settings without deleted records or a save action", () => {
  setup();
  expect(screen.getByRole("group", { name: "Archived review" })).toBeTruthy();
  expect(screen.queryByRole("group", { name: "Active work" })).toBeNull();
  expect(screen.queryByText("Deleted conversation")).toBeNull();
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  expect(screen.queryByText("Session cleanup")).toBeNull();
  expect(screen.getByRole("button", { name: "Load more" })).toBeTruthy();
});

it("does not restore a session from a version read on a previous connection", async () => {
  const { context, mutate } = setup();
  let finish!: () => void;
  vi.mocked(request).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () =>
          resolve({ status: 200, headers: { etag: '"7"' }, data: archived });
      }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Restore session" }));
  await act(async () => {
    context.api.clear();
    finish();
  });
  expect(mutate).not.toHaveBeenCalled();
});

it("restores a session with its fresh version and retains the remaining pagination cursor", async () => {
  const { context, mutate } = setup();
  fireEvent.click(screen.getByRole("button", { name: "Restore session" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith("patchSession", {
      path: { session_id: "s2" },
      headers: { "If-Match": '"7"' },
      body: { archived: false },
    }),
  );
  await waitFor(() =>
    expect(screen.queryByRole("group", { name: "Archived review" })).toBeNull(),
  );
  expect(screen.getByRole("button", { name: "Load more" })).toBeTruthy();
  expect(context.notice).toHaveBeenCalledWith("Session restored.");
  expect(context.selectSession).not.toHaveBeenCalled();
});

it("opens history and sends archived session deletion through the existing confirmation", () => {
  const { context, mutate } = setup();
  const row = within(screen.getByRole("group", { name: "Archived review" }));
  fireEvent.click(row.getByRole("button", { name: "Archived review" }));
  expect(context.selectSession).toHaveBeenCalledWith("s2");
  fireEvent.click(row.getByRole("button", { name: "Delete session" }));
  expect(context.openAction).toHaveBeenCalledWith({
    operation: "deleteSession",
    options: { path: { session_id: "s2" } },
  });
  expect(mutate).not.toHaveBeenCalled();
});

it("keeps an archived session visible when restoring conflicts", async () => {
  const { context, mutate } = setup();
  mutate.mockRejectedValueOnce(new Error("Session changed"));
  fireEvent.click(screen.getByRole("button", { name: "Restore session" }));
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith("Session changed"),
  );
  expect(screen.getByRole("group", { name: "Archived review" })).toBeTruthy();
});

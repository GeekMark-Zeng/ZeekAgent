// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { OpenWorkspaceButton } from "../../apps/studio/src/features/workspaces/OpenWorkspaceButton";
import { openWorkspace } from "../../apps/studio/src/features/workspaces/open-workspace";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../../apps/studio/src/features/workspaces/open-workspace", () => ({
  openWorkspace: vi.fn(),
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
it("selects the opened workspace and leaves the previous session", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const workspace = {
    id: "ws_new",
    name: "New project",
    root_path: "C:/Projects/New",
  };
  vi.mocked(openWorkspace).mockResolvedValue(workspace);
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <OpenWorkspaceButton primary />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Open folder" }));
  await waitFor(() =>
    expect(context.selectWorkspace).toHaveBeenCalledWith("ws_new"),
  );
  expect(context.selectSession).toHaveBeenCalledWith("");
  expect(
    context.api.snapshot(
      context.api.key("getWorkspace", { path: { workspace_id: "ws_new" } }),
    ).data,
  ).toEqual(workspace);
});
it("ignores an opened folder when its connection changed while waiting", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  let resolve!: (value: { id: string }) => void;
  vi.mocked(openWorkspace).mockImplementation(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const ui = (endpoint: string) => (
    <PreferencesProvider>
      <ClientTestContext value={{ ...context, endpoint }}>
        <OpenWorkspaceButton primary />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(ui(context.endpoint));
  fireEvent.click(screen.getByRole("button", { name: "Open folder" }));
  view.rerender(ui("http://127.0.0.1:9876"));
  await act(async () => resolve({ id: "ws_old_connection" }));
  expect(context.selectWorkspace).not.toHaveBeenCalled();
  expect(context.selectSession).not.toHaveBeenCalled();
  expect(context.notice).not.toHaveBeenCalled();
});

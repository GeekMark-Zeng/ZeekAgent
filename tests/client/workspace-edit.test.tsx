// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { ActionDialog } from "../../apps/studio/src/features/shared/ActionDialog";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
vi.mock("../../packages/desktop-bridge/channel-client", () => ({ request: vi.fn() }));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

it("edits workspace details through a focused form while retaining the version precondition", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    dialog: {
      operation: "patchWorkspace",
      options: { path: { workspace_id: "w1" } },
    },
  });
  const row = {
    id: "w1",
    version: 7,
    name: "Project",
    root_path: "C:/Project",
    archived: false,
  };
  context.api.set("getWorkspace", { path: { workspace_id: "w1" } }, row);
  const mutate = vi.spyOn(context.api, "mutate").mockResolvedValue({
    status: 200,
    headers: {},
    data: { ...row, version: 8 },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.change(await screen.findByRole("textbox", { name: "Name" }), {
    target: { value: "Renamed" },
  });
  expect(screen.queryByRole("textbox", { name: "Workspace id" })).toBeNull();
  expect(screen.queryByRole("textbox", { name: "Current version" })).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", { name: /Archived/ }));
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith("patchWorkspace", {
      path: { workspace_id: "w1" },
      headers: { "If-Match": '"7"' },
      body: { name: "Renamed", archived: true },
    }),
  );
  expect(context.closeDialog).toHaveBeenCalled();
});

it("cancels workspace edits without submitting the form", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    dialog: {
      operation: "patchWorkspace",
      options: { path: { workspace_id: "w1" } },
    },
  });
  context.api.set(
    "getWorkspace",
    { path: { workspace_id: "w1" } },
    { id: "w1", version: 1, name: "Original", root_path: "C:/Project" },
  );
  const mutate = vi
    .spyOn(context.api, "mutate")
    .mockResolvedValue({ status: 200, headers: {}, data: {} });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.change(await screen.findByRole("textbox", { name: "Name" }), {
    target: { value: "Unsaved" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(context.closeDialog).toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
});

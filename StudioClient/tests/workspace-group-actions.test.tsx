// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspaceSessionGroup } from "../src/features/conversation/WorkspaceSessionGroup";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

async function show(status: string, workspaceId = "w1") {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  vi.spyOn(context.api, "read").mockImplementation(async (operation) =>
    operation === "getWorkspace"
      ? { id: workspaceId, name: "Project", version: 9 }
      : { status },
  );
  vi.spyOn(context.api, "mutate").mockResolvedValue({
    status: 200,
    headers: {},
    data: { id: workspaceId, name: "Project", version: 10, archived: true },
  });
  await act(async () => {
    render(
      <PreferencesProvider>
        <ClientTestContext value={context}>
          <WorkspaceSessionGroup
            workspaceId={workspaceId}
            workspace={{
              id: workspaceId,
              name: "Project",
              root_path: "C:/Project",
            }}
          >
            <button>Previous conversation</button>
          </WorkspaceSessionGroup>
        </ClientTestContext>
      </PreferencesProvider>,
    );
  });
  return context;
}

it.each(["available", "missing"])(
  "offers direct editing of a %s directory without changing the conversation",
  async (status) => {
    const context = await show(status);
    fireEvent.click(screen.getByRole("button", { name: "Rename workspace" }));
    expect(context.openAction).toHaveBeenCalledExactlyOnceWith({
      operation: "patchWorkspace",
      options: { path: { workspace_id: "w1" } },
    });
    expect(context.selectSession).not.toHaveBeenCalled();
    expect(context.selectWorkspace).not.toHaveBeenCalled();
    expect(!!screen.queryByLabelText("Directory not found")).toBe(
      status === "missing",
    );
    expect(screen.getByRole("group", { name: "Project" })).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: "Manage workspaces" }),
    ).toBeNull();
  },
);

it("does not offer directory management on workspace-free conversations", async () => {
  await show("available", "");
  expect(screen.getByRole("heading", { name: "No workspace" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: /workspace$/ })).toBeNull();
});

it("opens deletion review without mutating the workspace", async () => {
  const context = await show("missing");
  fireEvent.click(screen.getByRole("button", { name: "Delete workspace" }));
  expect(context.openAction).toHaveBeenCalledExactlyOnceWith({
    operation: "deleteWorkspace",
    options: { path: { workspace_id: "w1" } },
  });
  expect(context.api.mutate).not.toHaveBeenCalled();
});

it("archives from the sidebar using a fresh version and prevents duplicate submissions", async () => {
  const context = await show("missing");
  let resolve!: (value: unknown) => void;
  vi.mocked(context.api.read).mockReturnValueOnce(
    new Promise((done) => {
      resolve = done;
    }),
  );
  const button = screen.getByRole("button", { name: "Archive workspace" });
  fireEvent.click(button);
  fireEvent.click(button);
  expect((button as HTMLButtonElement).disabled).toBe(true);
  await act(async () => resolve({ id: "w1", version: 12 }));
  await waitFor(() =>
    expect(context.api.mutate).toHaveBeenCalledExactlyOnceWith(
      "patchWorkspace",
      {
        path: { workspace_id: "w1" },
        headers: { "If-Match": '"12"' },
        body: { archived: true },
      },
    ),
  );
  expect(context.notice).toHaveBeenCalledWith(
    "Workspace archived. Existing runs continue.",
  );
  expect(context.selectSession).not.toHaveBeenCalled();
});

it("reports an archive conflict and leaves the directory actions available", async () => {
  const context = await show("available");
  vi.mocked(context.api.mutate).mockRejectedValue(
    new Error("Workspace changed. Refresh and retry."),
  );
  fireEvent.click(screen.getByRole("button", { name: "Archive workspace" }));
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith(
      "Workspace changed. Refresh and retry.",
    ),
  );
  expect(
    (
      screen.getByRole("button", {
        name: "Archive workspace",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(false);
  expect(context.selectWorkspace).not.toHaveBeenCalled();
});

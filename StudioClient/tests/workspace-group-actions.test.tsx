// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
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
  vi.spyOn(context.api, "read").mockResolvedValue({ status });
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
  "opens workspace management from a %s directory without changing the conversation",
  async (status) => {
    const context = await show(status);
    fireEvent.click(screen.getByRole("button", { name: "Manage workspaces" }));
    expect(context.openAction).toHaveBeenCalledExactlyOnceWith({
      operation: "listWorkspaces",
    });
    expect(context.selectSession).not.toHaveBeenCalled();
    expect(context.selectWorkspace).not.toHaveBeenCalled();
    expect(!!screen.queryByLabelText("Directory not found")).toBe(
      status === "missing",
    );
    expect(screen.getByRole("group", { name: "Project" })).toBeTruthy();
  },
);

it("does not offer directory management on workspace-free conversations", async () => {
  await show("available", "");
  expect(screen.getByRole("heading", { name: "No workspace" })).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Manage workspaces" }),
  ).toBeNull();
});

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
import { ChangesPanel } from "../src/features/changes/ChangesPanel";
import { PanelVisibility } from "../src/features/docking/panel-visibility";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), downloadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);

const gitFiles = [
  {
    path: "game.js",
    area: "staged",
    status: "M",
    added_lines: 1,
    deleted_lines: 1,
  },
  {
    path: "game.js",
    area: "unstaged",
    status: "M",
    added_lines: 2,
    deleted_lines: 1,
  },
];
const response = (data: unknown) => ({ status: 200, headers: {}, data });

beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "getWorkspaceGitChanges")
      return response({
        workspace_id: options.path.workspace_id,
        state: "ready",
        branch: "main",
        revision: "git-1",
        files: gitFiles,
        total: 2,
        next_offset: null,
      });
    if (operation === "getWorkspaceGitDiff")
      return response({
        path: options.query.path,
        diff: `@@ -1 +1 @@\n-old\n+${options.query.area}\n`,
      });
    if (operation === "getRunChanges")
      return response({
        run_id: options.path.run_id,
        session_id: "s1",
        status: "succeeded",
        revision: "task-1",
        files: [
          { path: "task.js", kind: "add", added_lines: 3, deleted_lines: 0 },
        ],
        total: 1,
        next_offset: null,
        unknown_operations: 0,
        active_operations: 0,
      });
    if (operation === "getRunChangeDiff")
      return response({
        path: "task.js",
        diff: "@@ -0,0 +1 @@\n+recorded task bytes\n",
      });
    return response({ status: "ready" });
  });
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup() {
  const context = clientContext({ workspaceId: "w1" });
  const show = (
    workspace = "w1",
    run = "r1",
    status = "succeeded",
    visible = true,
  ) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <PanelVisibility.Provider value={visible}>
          <ChangesPanel
            session={{ id: "s1", workspace_id: workspace }}
            runId={run}
            run={{ id: run, status }}
          />
        </PanelVisibility.Provider>
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(show());
  return {
    context,
    update: (...args: Parameters<typeof show>) => view.rerender(show(...args)),
  };
}

it("switches between live Git areas and only the latest task's recorded files", async () => {
  setup();
  expect(
    await screen.findByRole("tab", { name: "Git workspace", selected: true }),
  ).toBeTruthy();
  const staged = await screen.findByRole("button", { name: "Staged: game.js" });
  fireEvent.click(staged);
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+staged"),
  );
  fireEvent.click(screen.getByRole("button", { name: "Unstaged: game.js" }));
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+unstaged"),
  );
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  expect(await screen.findByRole("button", { name: "task.js" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Staged: game.js" })).toBeNull();
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+recorded task bytes"),
  );
  expect(bridge.request).toHaveBeenCalledWith(
    "getRunChanges",
    expect.objectContaining({
      path: { run_id: "r1" },
    }),
  );
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "createChangeSet",
    ),
  ).toBe(false);
});

it("does not show a late diff from another workspace", async () => {
  let finish: (value: unknown) => void = () => {};
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) => {
    if (
      operation === "getWorkspaceGitDiff" &&
      options.path.workspace_id === "w1"
    ) {
      return new Promise((resolve) => {
        finish = resolve;
      });
    }
    return original(operation, options);
  });
  const { update } = setup();
  await screen.findByRole("button", { name: "Staged: game.js" });
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.some(
        ([operation]) => operation === "getWorkspaceGitDiff",
      ),
    ).toBe(true),
  );
  update("w2", "r2");
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+staged"),
  );
  await act(async () => {
    finish(
      response({ path: "game.js", diff: "@@ -0,0 +1 @@\n+old workspace\n" }),
    );
  });
  expect(screen.queryByText("+old workspace")).toBeNull();
});

it("explains a non-Git directory while preserving access to task changes", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) =>
    operation === "getWorkspaceGitChanges"
      ? response({
          workspace_id: "w1",
          state: "not_repository",
          files: [],
          total: 0,
        })
      : original(operation, options),
  );
  setup();
  expect(
    await screen.findByText("This workspace is not in a Git repository."),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+recorded task bytes"),
  );
});

it("refreshes task changes when the task reaches its terminal state", async () => {
  let complete = false;
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) =>
    operation === "getRunChanges" && !complete
      ? response({
          run_id: "r1",
          session_id: "s1",
          status: "running",
          revision: "empty",
          files: [],
          total: 0,
        })
      : original(operation, options),
  );
  const { update } = setup();
  update("w1", "r1", "running");
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  await screen.findByText("No confirmed file changes in this task.");
  complete = true;
  update("w1", "r1", "succeeded");
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+recorded task bytes"),
  );
});

it("marks unknown operations and unavailable previews without claiming there are no changes", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "getRunChanges")
      return response({
        run_id: "r1",
        session_id: "s1",
        status: "failed",
        revision: "task-1",
        unknown_operations: 1,
        files: [{ path: "image.png", kind: "add" }],
        total: 1,
      });
    if (operation === "getRunChangeDiff")
      return response({
        path: "image.png",
        binary: true,
        omitted_reason: "binary",
      });
    return original(operation, options);
  });
  setup();
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  expect(
    await screen.findByText(
      "Some operations have an unknown result. Only confirmed changes are listed.",
    ),
  ).toBeTruthy();
  expect(
    await screen.findByText("Binary content has no text diff."),
  ).toBeTruthy();
  expect(
    screen.queryByText("No confirmed file changes in this task."),
  ).toBeNull();
});

it("rejects a continuation from a different listing revision", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation !== "getWorkspaceGitChanges")
      return original(operation, options);
    return response({
      workspace_id: "w1",
      state: "ready",
      revision: options.query.offset ? "new" : "old",
      files: options.query.offset
        ? [{ path: "unexpected.js", area: "untracked", status: "??" }]
        : gitFiles,
      total: 3,
      next_offset: options.query.offset ? null : 2,
    });
  });
  setup();
  fireEvent.click(
    await screen.findByRole("button", { name: "Load more changes" }),
  );
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("Refresh the list"),
  );
  expect(screen.queryByText("unexpected.js")).toBeNull();
});

it("stops focus refreshes while the changes panel is hidden", async () => {
  const { update } = setup();
  await screen.findByRole("button", { name: "Staged: game.js" });
  update("w1", "r1", "succeeded", false);
  const count = bridge.request.mock.calls.length;
  fireEvent.focus(window);
  await act(async () => {});
  expect(bridge.request.mock.calls.length).toBe(count);
  update("w1", "r1", "succeeded", true);
  await waitFor(() =>
    expect(bridge.request.mock.calls.length).toBeGreaterThan(count),
  );
});

it("supports keyboard switching between the two change sources", async () => {
  setup();
  const tabs = await screen.findByRole("tablist", { name: "Change source" });
  const git = within(tabs).getByRole("tab", { name: "Git workspace" });
  git.focus();
  fireEvent.keyDown(git, { key: "ArrowRight" });
  expect(
    within(tabs).getByRole("tab", { name: "Latest task", selected: true }),
  ).toBe(document.activeElement);
});

it("finishes loading after the panel is hidden and reopened during its first request", async () => {
  let finish: (value: unknown) => void = () => {};
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const { update } = setup();
  await waitFor(() => expect(bridge.request).toHaveBeenCalled());
  update("w1", "r1", "succeeded", false);
  update("w1", "r1", "succeeded", true);
  await act(async () => {
    finish(
      await original("getWorkspaceGitChanges", {
        path: { workspace_id: "w1" },
      }),
    );
  });
  expect(
    await screen.findByRole("button", { name: "Staged: game.js" }),
  ).toBeTruthy();
});

it("finishes a diff after switching away and back while the preview is loading", async () => {
  let finish: (value: unknown) => void = () => {};
  const original = bridge.request.getMockImplementation()!;
  let first = true;
  bridge.request.mockImplementation(async (operation, options) => {
    if (first && operation === "getWorkspaceGitDiff") {
      first = false;
      return new Promise((resolve) => {
        finish = resolve;
      });
    }
    return original(operation, options);
  });
  setup();
  await screen.findByRole("button", { name: "Staged: game.js" });
  await waitFor(() => expect(first).toBe(false));
  fireEvent.click(screen.getByRole("button", { name: "Unstaged: game.js" }));
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+unstaged"),
  );
  fireEvent.click(screen.getByRole("button", { name: "Staged: game.js" }));
  await act(async () => {
    finish(response({ path: "game.js", diff: "@@ -1 +1 @@\n-old\n+staged\n" }));
  });
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+staged"),
  );
});

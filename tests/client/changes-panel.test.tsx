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
import { EventRefresh } from "../../packages/client-core/events/event-refresh";
import type { ServiceEvent } from "../../packages/client-sdk/protocol";
import { ChangesPanel } from "../../apps/studio/src/features/changes/ChangesPanel";
import { PanelVisibility } from "../../apps/studio/src/features/docking/panel-visibility";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  downloadFile: vi.fn(),
  subscribe: vi.fn(),
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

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

it("reaches the last diff row by scrolling without mounting the entire file", async () => {
  const previous = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation !== "getWorkspaceGitDiff")
      return previous(operation, options);
    const offset = options.query.offset ?? 0;
    const total = 12000;
    return response({
      path: options.query.path,
      page: {
        document_id: "original",
        view: options.query.view,
        offset,
        total_rows: total,
        comparison_status: "ready",
        page_size: 64,
        rows: Array.from(
          { length: Math.min(64, total - offset) },
          (_, index) => ({
            number: offset + index + 1,
            kind: "added",
            content: "Line " + (offset + index + 1),
          }),
        ),
      },
    });
  });
  setup();
  const viewport = await screen.findByRole("region", { name: "File contents" });
  const contents = () =>
    Array.from(viewport.querySelectorAll("code"), (node) => node.textContent);
  await waitFor(() => expect(contents()).toContain("Line 1"));
  fireEvent.keyDown(viewport, { key: "End" });
  await waitFor(() => expect(contents()).toContain("Line 12000"));
  expect(viewport.querySelectorAll("code").length).toBeLessThan(100);
  expect(screen.queryByText("Show more diff lines")).toBeNull();
  expect(
    bridge.request.mock.calls
      .filter(
        ([op, opts]) => op === "getWorkspaceGitDiff" && opts.query.offset > 0,
      )
      .every(([, opts]) => opts.query.document_id === "original"),
  ).toBe(true);
});

beforeEach(() => {
  bridge.subscribe.mockImplementation((_scope, callback) => {
    queueMicrotask(() =>
      callback({
        type: "stream_event",
        event: {
          type: "workspace.watch_ready",
          payload: { workspace_id: _scope.workspace_id },
        },
      }),
    );
    return () => {};
  });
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
    if (operation === "getSessionFileChanges")
      return response({
        run_id: "r1",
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

function setup(context = clientContext({ workspaceId: "w1" })) {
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
            session={{ id: "s1", workspace_id: workspace, active_run_id: run }}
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
  const staged = await screen.findByRole("treeitem", {
    name: "Staged: game.js",
  });
  fireEvent.click(staged);
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+staged"),
  );
  fireEvent.click(screen.getByRole("treeitem", { name: "Unstaged: game.js" }));
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+unstaged"),
  );
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  expect(await screen.findByRole("treeitem", { name: "task.js" })).toBeTruthy();
  expect(
    screen.queryByRole("treeitem", { name: "Staged: game.js" }),
  ).toBeNull();
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+recorded task bytes"),
  );
  expect(bridge.request).toHaveBeenCalledWith(
    "getSessionFileChanges",
    expect.objectContaining({
      path: { session_id: "s1" },
    }),
  );
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "createChangeSet",
    ),
  ).toBe(false);
  for (const name of [
    "Capture changes",
    "Review changes",
    "Apply accepted files",
  ])
    expect(screen.queryByRole("button", { name })).toBeNull();
});

it("reveals the exact delivered file again after its directory was collapsed", async () => {
  const context = clientContext({ workspaceId: "w1" });
  const path = "src/game.js";
  const files = [
    { path: "README.md", after_artifact_id: "readme" },
    { path, after_artifact_id: "old-game" },
  ];
  const onDeliveryChange = vi.fn();
  const view = () => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ChangesPanel
          session={{ id: "s1", workspace_id: "w1", active_run_id: "new-run" }}
          delivery={{
            runId: "older-run",
            messageId: "old-answer",
            path,
            files,
          }}
          onDeliveryChange={onDeliveryChange}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const ui = render(view());
  const file = () =>
    screen.getByRole("treeitem", { name: path, selected: true });
  await screen.findByRole("treeitem", { name: path, selected: true });
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+recorded task bytes"),
  );
  expect(bridge.request).toHaveBeenCalledWith(
    "getRunChangeDiff",
    expect.objectContaining({
      path: { run_id: "older-run" },
      query: { path, view: "diff", delivery_message_id: "old-answer" },
    }),
  );
  expect(
    bridge.request.mock.calls.some(
      ([op]) =>
        op === "getSessionFileChanges" || op === "getWorkspaceGitChanges",
    ),
  ).toBe(false);
  fireEvent.click(screen.getByRole("treeitem", { name: "src/" }));
  expect(screen.queryByRole("treeitem", { name: path })).toBeNull();
  ui.rerender(view());
  await waitFor(() => expect(file()).toBe(document.activeElement));
  fireEvent.click(
    screen.getByRole("tab", { name: "Latest task", selected: true }),
  );
  expect(onDeliveryChange).toHaveBeenCalledWith(undefined);
});

it("reads a reverified file from its exact delivery as numbered source", async () => {
  const options = { path: "schema.txt", delivery_message_id: "verified-answer", view: "after" };
  bridge.request.mockImplementation(async op => op === "getRunChangeDiff" ? response({
    path: "schema.txt",
    page: {
      document_id: "snapshot", view: "after", offset: 0, total_rows: 1, comparison_status: "ready", page_size: 64,
      rows: [{ number: 1, kind: "context", content: "same verified bytes" }],
    },
  }) : response({ items: [] }));
  render(<PreferencesProvider><ClientTestContext value={clientContext({ workspaceId: "producer" })}>
    <ChangesPanel session={{ id: "published", workspace_id: "producer", active_run_id: "next-run" }}
      delivery={{ runId: "published-run", messageId: "verified-answer", path: "schema.txt",
        files: [{ path: "schema.txt", revalidated: true }] }} />
  </ClientTestContext></PreferencesProvider>);
  await screen.findByText("same verified bytes");
  expect(screen.getByText("Reverified without changes")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Before change" })).toBeNull();
  expect(bridge.request).toHaveBeenCalledWith("getRunChangeDiff", {
    path: { run_id: "published-run" }, query: options,
  });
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
  await screen.findByRole("treeitem", { name: "Staged: game.js" });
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

it("refreshes task changes after a confirmed file effect", async () => {
  let complete = false;
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) =>
    operation === "getSessionFileChanges" && !complete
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
  const { update, context } = setup();
  update("w1", "r1", "running");
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  await screen.findByText("No task in this session has changed files yet.");
  complete = true;
  act(() =>
    new EventRefresh(context.api).accept({
      type: "files.changed",
      session_id: "s1",
      payload: {},
    } as ServiceEvent),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+recorded task bytes"),
  );
});

it("marks unknown operations and unavailable previews without claiming there are no changes", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "getSessionFileChanges")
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
    screen.queryByText("No task in this session has changed files yet."),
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

it("preserves loaded changes when the window gains focus or the panel is reopened", async () => {
  const { update } = setup();
  await screen.findByRole("treeitem", { name: "Staged: game.js" });
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+staged"),
  );
  const count = bridge.request.mock.calls.length;
  fireEvent.focus(window);
  await act(async () => {});
  update("w1", "r1", "succeeded", false);
  fireEvent.focus(window);
  await act(async () => {});
  update("w1", "r1", "succeeded", true);
  await act(async () => {});
  expect(bridge.request.mock.calls.length).toBe(count);
});

it("renders changed files as expandable directory trees", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) =>
    operation === "getWorkspaceGitChanges"
      ? response({
          state: "ready",
          revision: "git-tree",
          files: [
            { path: "game/src/rules.js", area: "unstaged" },
            { path: "game/tests/rules.test.js", area: "unstaged" },
          ],
          total: 2,
        })
      : original(operation, options),
  );
  setup();
  const tree = await screen.findByRole("tree", { name: "Unstaged" });
  const folder = within(tree).getByRole("treeitem", { name: "game/" });
  expect(folder.getAttribute("aria-expanded")).toBe("true");
  fireEvent.click(folder);
  expect(
    within(tree).queryByRole("treeitem", {
      name: "Unstaged: game/src/rules.js",
    }),
  ).toBeNull();
  fireEvent.click(folder);
  fireEvent.click(
    within(tree).getByRole("treeitem", { name: "Unstaged: game/src/rules.js" }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("game/src/rules.js"),
  );
  expect(within(tree).queryByText("unchanged.js")).toBeNull();
});

it("does not show a snapshot action for an ordinary text diff", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) =>
    operation === "getSessionFileChanges"
      ? response({
          run_id: "r1",
          revision: "task-1",
          files: [{ path: "task.js", after_artifact_id: "a1" }],
          total: 1,
        })
      : original(operation, options),
  );
  setup();
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+recorded task bytes"),
  );
  expect(screen.queryByRole("button", { name: "View snapshots" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Inspect recorded files" }),
  ).toBeNull();
});

it("refreshes on file notifications and defers hidden reads until the panel is visible", async () => {
  const { update } = setup();
  await screen.findByRole("treeitem", { name: "Staged: game.js" });
  const count = () =>
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "getWorkspaceGitChanges",
    ).length;
  const initial = count();
  const deliver = bridge.subscribe.mock.calls[0][1];
  await act(async () => {
    for (let i = 0; i < 3; i++)
      deliver({
        type: "stream_event",
        event: {
          type: "workspace.files_changed",
          payload: { workspace_id: "w1" },
        },
      });
    await new Promise((resolve) => setTimeout(resolve, 200));
  });
  expect(count()).toBe(initial + 1);
  update("w1", "r1", "succeeded", false);
  await act(async () => {
    deliver({
      type: "stream_event",
      event: {
        type: "workspace.files_changed",
        payload: { workspace_id: "w1" },
      },
    });
    await new Promise((resolve) => setTimeout(resolve, 200));
  });
  expect(count()).toBe(initial + 1);
  update("w1", "r1", "succeeded", true);
  await waitFor(() => expect(count()).toBe(initial + 2));
  expect(bridge.subscribe).toHaveBeenCalledTimes(1);
});

it("resynchronizes cached files when starting a new workspace observer", async () => {
  const context = clientContext({ workspaceId: "w1" });
  context.api.set(
    "getWorkspaceGitChanges",
    { path: { workspace_id: "w1" }, query: { limit: 200 } },
    {
      workspace_id: "w1",
      state: "ready",
      revision: "old",
      files: [{ path: "old.js", area: "staged" }],
      total: 1,
    },
  );
  setup(context);
  expect(
    await screen.findByRole("treeitem", { name: "Staged: game.js" }),
  ).toBeTruthy();
  expect(screen.queryByRole("treeitem", { name: "Staged: old.js" })).toBeNull();
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "getWorkspaceGitChanges",
    ),
  ).toHaveLength(1);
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
    await screen.findByRole("treeitem", { name: "Staged: game.js" }),
  ).toBeTruthy();
});

it.each(["ready", "pending"])("releases the previous %s diff when changing files", async (state) => {
  const context = clientContext({ workspaceId: "w1" });
  const { api } = context;
  const original = bridge.request.getMockImplementation()!;
  let finish: () => void = () => {};
  const held = new Promise<void>((resolve) => {
    finish = resolve;
  });
  bridge.request.mockImplementation(async (operation, options) => {
    if (state === "pending" && operation === "getWorkspaceGitDiff" && options.query.area === "staged")
      await held;
    return original(operation, options);
  });
  const preview = (area: string) =>
    api.snapshot(api.key("getWorkspaceGitDiff", {
      path: { workspace_id: "w1" },
      query: { area, path: "game.js", view: "diff", revision: "git-1" },
    }));
  setup(context);
  await waitFor(() =>
    expect(state === "pending" ? preview("staged").loading : preview("staged").loaded).toBe(true),
  );
  fireEvent.click(screen.getByRole("treeitem", { name: "Unstaged: game.js" }));
  await waitFor(() => expect(preview("unstaged").loaded).toBe(true));
  await act(async () => finish());
  expect(preview("staged")).toEqual({ loaded: false, loading: false });
  expect(preview("unstaged").data).toMatchObject({ path: "game.js" });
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
  await screen.findByRole("treeitem", { name: "Staged: game.js" });
  await waitFor(() => expect(first).toBe(false));
  fireEvent.click(screen.getByRole("treeitem", { name: "Unstaged: game.js" }));
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+unstaged"),
  );
  fireEvent.click(screen.getByRole("treeitem", { name: "Staged: game.js" }));
  await act(async () => {
    finish(response({ path: "game.js", diff: "@@ -1 +1 @@\n-old\n+staged\n" }));
  });
  expect(bridge.request.mock.calls.filter(
    ([op, options]) => op === "getWorkspaceGitDiff" && options.query.area === "staged",
  )).toHaveLength(1);
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+staged"),
  );
});

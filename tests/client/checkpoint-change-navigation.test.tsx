// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import type { RecordValue } from "../../packages/client-core/records";
import { ClientTestContext, clientContext } from "./client-test-context";
import { CheckpointsPanel } from "../../apps/studio/src/features/conversation/CheckpointsPanel";
import { ChangesPanel } from "../../apps/studio/src/features/changes/ChangesPanel";
import type { DeliveryChange } from "../../apps/studio/src/features/changes/use-change-overview";
import type { CheckpointTarget } from "../../apps/studio/src/features/shared/use-checkpoint-details";
const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

function row(run: string, id: string, step: number, paths: string[]) {
  return {
    source_run_id: run,
    generation: 1,
    superstep: step,
    checkpoint_ref: { checkpoint_id: id, thread_id: run, checkpoint_ns: "" },
    position: "verification",
    recoverable: true,
    changed_paths: paths,
    changed_path_count: paths.length,
    saved_at: "2026-11-08T11:45:48Z",
  };
}
const recent = row("task", "new-save", 12, ["new.js"]);
const earlier = row("task", "old-save", 4, ["old.js", "shared.js"]);
const unrelated = row("other", "other-save", 3, ["private.js"]);
const latest = {
  run_id: "task",
  total: 2,
  revision: "whole",
  files: [{ path: "all.js" }, { path: "shared.js" }],
};
const first = {
  snapshot_cursor: "frozen",
  next_cursor: "next",
  items: [unrelated, recent],
};
function setup(
  initial?: DeliveryChange,
  timeline = false,
  hasNetChanges = true,
  pages: { newest: RecordValue[]; older: RecordValue[]; paths?: string[] } = {
    newest: first.items,
    older: [earlier],
  },
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext();
  const newest = { ...first, items: pages.newest };
  client.api.set("listCheckpoints", { path: { session_id: "s" } }, newest);
  bridge.request.mockImplementation(async (op, options) => {
    let data: unknown = {};
    if (op === "listCheckpoints")
      data = options.query?.cursor
        ? { snapshot_cursor: "frozen", next_cursor: null, items: pages.older }
        : newest;
    if (op === "getCheckpointDetails" && pages.paths) {
      data = {
        session_id: options.path.session_id,
        source_run_id: options.query.run_id,
        checkpoint_id: options.path.checkpoint_id,
        section: options.query.section,
        total: pages.paths.length,
        paths: pages.paths,
        items: [],
        next_offset: null,
      };
    }
    if (op === "getSessionFileChanges") data = hasNetChanges ? latest : null;
    if (op === "getRunChanges")
      data = { ...latest, run_id: options.path.run_id };
    if (op === "getRunChangeDiff")
      data = {
        diff: "@@ -0 +1 @@\n+" + (options.query.checkpoint_id || "whole task"),
      };
    return { status: 200, headers: {}, data };
  });
  function Session() {
    const [change, select] = useState<DeliveryChange | undefined>(initial);
    const [showTimeline, show] = useState(timeline);
    const [reveal, setReveal] = useState<CheckpointTarget | undefined>(
      timeline && initial?.checkpointId
        ? {
            sessionId: "s",
            runId: initial.runId,
            checkpointId: initial.checkpointId,
          }
        : undefined,
    );
    return showTimeline ? (
      <CheckpointsPanel
        sessionId="s"
        reveal={reveal}
        onOpenChange={(target) => {
          select(target);
          show(false);
        }}
      />
    ) : (
      <ChangesPanel
        session={{ id: "s" }}
        delivery={change}
        onDeliveryChange={select}
        onOpenCheckpoint={(target) => {
          setReveal(target);
          show(true);
        }}
      />
    );
  }
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <Session />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}
it("reads the finished checkpoint list when returning from another conversation", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext();
  const options = { path: { session_id: "working" } };
  client.api.set("listCheckpoints", options, { items: [{ ...earlier, recoverable: false }] });
  bridge.request.mockImplementation(async (op, request) => ({
    data: { items: op === "listCheckpoints" && request.path.session_id === "working" ? [recent, earlier] : [] },
  }));
  const timeline = (session: string) => (
    <PreferencesProvider>
      <ClientTestContext value={client}><CheckpointsPanel sessionId={session} /></ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(timeline("working"));
  expect(screen.getByRole("button", { name: /Step 4/ })).toBeTruthy();
  view.rerender(timeline("other"));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("listCheckpoints", { path: { session_id: "other" } }));
  view.rerender(timeline("working"));
  expect(await screen.findByRole("button", { name: /Step 12/ })).toBeTruthy();
  expect(bridge.request.mock.calls.filter(([op, arg]) =>
    op === "listCheckpoints" && arg.path.session_id === "working")).toHaveLength(1);
});

it("keeps resolving an older checkpoint when its catalog is refreshed during paging", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext();
  const options = { path: { session_id: "s" } };
  client.api.set("listCheckpoints", options, first);
  const page = {
    snapshot_cursor: "frozen",
    next_cursor: null,
    items: [earlier],
  };
  let finish: (value: unknown) => void = () => {};
  bridge.request
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValue({ data: page });
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <CheckpointsPanel
          sessionId="s"
          reveal={{ sessionId: "s", runId: "task", checkpointId: "old-save" }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await waitFor(() => expect(bridge.request).toHaveBeenCalled());
  act(() => client.api.set("listCheckpoints", options, { ...first }));
  await act(async () => {
    finish({ data: page });
  });
  const summary = await screen.findByRole("button", { name: /Step 4/ });
  await waitFor(() => expect(document.activeElement).toBe(summary));
});

const oldFile = {
  sessionId: "s",
  runId: "task",
  checkpointId: "old-save",
  path: "shared.js",
  pathCount: 2,
  files: [{ path: "old.js" }, { path: "shared.js" }],
};
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  localStorage.clear();
});

it.each([
  {
    source: "delivery",
    preview: ["old.js", "shared.js"],
    paths: ["old.js", "shared.js"],
    selected: "shared.js",
  },
  {
    source: "task",
    preview: ["old.js"],
    paths: ["old.js", "shared.js"],
    selected: "shared.js",
  },
  {
    source: "task",
    preview: ["old.js"],
    paths: ["old.js", "different.js"],
    selected: "old.js",
  },
])(
  "opens only $selected when switching from $source to a checkpoint with $paths",
  async ({ source, preview, paths, selected }) => {
    setup(
      source === "delivery"
        ? {
            runId: "task",
            messageId: "delivered",
            path: "shared.js",
            files: latest.files,
          }
        : undefined,
      false,
      true,
      { newest: [{ ...earlier, changed_paths: preview }], older: [], paths },
    );
    if (source === "task") {
      fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
      fireEvent.click(
        await screen.findByRole("treeitem", { name: "shared.js" }),
      );
    }
    await screen.findByRole("treeitem", { name: "shared.js", selected: true });
    fireEvent.click(screen.getByRole("radio", { name: "By checkpoint" }));
    await waitFor(() =>
      expect(
        screen.getByRole("region", { name: "File diff" }).textContent,
      ).toContain("+old-save"),
    );
    expect(
      screen.getByRole("treeitem", { name: selected, selected: true }),
    ).toBeTruthy();
    const requested = bridge.request.mock.calls
      .filter(
        ([op, options]) =>
          op === "getRunChangeDiff" &&
          options.query?.checkpoint_id === "old-save",
      )
      .map(([, options]) => options.query.path);
    expect(requested).toEqual([selected]);
  },
);

it("selects a checkpoint of the displayed task and switches back to the whole run", async () => {
  setup();
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  await screen.findByRole("treeitem", { name: "all.js" });
  expect(
    bridge.request.mock.calls.some(([op]) => op === "listCheckpoints"),
  ).toBe(false);
  fireEvent.click(screen.getByRole("radio", { name: "By checkpoint" }));
  const picker = await screen.findByRole("button", {
    name: "Choose checkpoint",
  });
  fireEvent.click(picker);
  expect(await screen.findByRole("option", { name: /Step 4/ })).toBeTruthy();
  expect(screen.queryByRole("option", { name: /Step 3/ })).toBeNull();
  fireEvent.click(screen.getByRole("option", { name: /Step 4/ }));
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+old-save"),
  );
  expect(screen.queryByRole("treeitem", { name: "new.js" })).toBeNull();
  fireEvent.click(screen.getByRole("radio", { name: "All changes" }));
  await screen.findByRole("treeitem", { name: "all.js" });
  expect(
    screen.queryByRole("button", { name: "Choose checkpoint" }),
  ).toBeNull();
  expect(
    await screen.findByRole("tab", { name: "Latest task", selected: true }),
  ).toBeTruthy();
});

it("reveals an older timeline entry beyond the first page and returns to its exact file", async () => {
  setup(oldFile, true);
  const summary = await screen.findByRole("button", { name: /Step 4/ });
  await waitFor(() => {
    expect(summary.getAttribute("aria-expanded")).toBe("true");
    expect(summary).toBe(document.activeElement);
  });
  fireEvent.click(screen.getByRole("button", { name: "shared.js" }));
  expect(
    await screen.findByRole("radio", { name: "By checkpoint", checked: true }),
  ).toBeTruthy();
  expect(
    screen.getByRole("treeitem", { name: "shared.js", selected: true }),
  ).toBeTruthy();
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+old-save"),
  );
  const jump = screen.getByRole("button", { name: "Open checkpoint" });
  expect(jump.textContent).toBe("");
  expect(jump.getAttribute("data-tooltip")).toBe("Open checkpoint");
  fireEvent.click(jump);
  const returned = await screen.findByRole("button", { name: /Step 4/ });
  await waitFor(() => expect(returned).toBe(document.activeElement));
  expect(
    within(returned.closest("li")!).getByRole("button", { name: "shared.js" }),
  ).toBeTruthy();
});

it("opens a known checkpoint file without fetching older pages until the picker is opened", async () => {
  setup({
    ...oldFile,
    checkpointId: "new-save",
    path: "new.js",
    pathCount: 1,
    files: [{ path: "new.js" }],
  });
  await waitFor(() =>
    expect(
      screen.getByRole("region", { name: "File diff" }).textContent,
    ).toContain("+new-save"),
  );
  expect(
    bridge.request.mock.calls.filter(([op]) => op === "listCheckpoints"),
  ).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Choose checkpoint" }));
  expect(await screen.findByRole("option", { name: /Step 4/ })).toBeTruthy();
});

it("can inspect a saved checkpoint when the session has no remaining net changes", async () => {
  setup(undefined, false, false);
  fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
  await screen.findByText("No task in this session has changed files yet.");
  fireEvent.click(screen.getByRole("radio", { name: "By checkpoint" }));
  expect(
    await screen.findByRole("treeitem", { name: "private.js", selected: true }),
  ).toBeTruthy();
});

it.each(["task", "archived"])(
  "switches directly from a checkpoint to its whole task with a cold session overview (%s)",
  async (runId) => {
    setup({ ...oldFile, runId });
    expect(
      screen.queryByRole("button", { name: "Show latest task" }),
    ).toBeNull();
    fireEvent.click(await screen.findByRole("radio", { name: "All changes" }));
    await screen.findByRole("treeitem", { name: "shared.js", selected: true });
    expect(
      await screen.findByRole("treeitem", { name: "all.js" }),
    ).toBeTruthy();
    expect(
      bridge.request.mock.calls.some(
        ([op, options]) =>
          op === "getRunChanges" && options.path.run_id === runId,
      ),
    ).toBe(true);
    expect(
      bridge.request.mock.calls.some(([op]) => op === "getSessionFileChanges"),
    ).toBe(false);
  },
);

it("can choose the whole run directly from a delivered file snapshot", async () => {
  setup({
    runId: "archived",
    messageId: "answer",
    path: "published.js",
    files: [{ path: "published.js" }],
  });
  await screen.findByRole("treeitem", { name: "published.js", selected: true });
  expect(
    screen.getByRole("radio", { name: "All changes", checked: false }),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Change range" }));
  fireEvent.click(
    screen.getByRole("option", { name: "All changes", selected: false }),
  );
  await screen.findByRole("treeitem", { name: "all.js" });
  expect(screen.queryByRole("treeitem", { name: "published.js" })).toBeNull();
  expect(
    bridge.request.mock.calls.some(
      ([op, options]) =>
        op === "getRunChanges" && options.path.run_id === "archived",
    ),
  ).toBe(true);
});

it("switches ranges in the compact menu and can return from an older task to the latest", async () => {
  setup({ ...oldFile, runId: "archived" });
  const range = () => screen.getByRole("button", { name: "Change range" });
  fireEvent.keyDown(range(), { key: "ArrowDown" });
  expect(
    screen.getByRole("option", { name: "By checkpoint", selected: true }),
  ).toBeTruthy();
  expect(
    within(screen.getByRole("listbox"))
      .getAllByRole("option")
      .map((option) => option.getAttribute("aria-label")),
  ).toEqual(["All changes", "By checkpoint"]);
  fireEvent.click(screen.getByRole("option", { name: "All changes" }));
  await screen.findByRole("treeitem", { name: "all.js" });
  expect(
    bridge.request.mock.calls.some(
      ([op, options]) =>
        op === "getRunChanges" && options.path.run_id === "archived",
    ),
  ).toBe(true);
  fireEvent.click(range());
  expect(
    screen.getByRole("option", { name: "All changes", selected: true }),
  ).toBeTruthy();
  fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });
  fireEvent.click(
    screen.getByRole("tab", { name: "Latest task", selected: true }),
  );
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.some(
        ([op, options]) =>
          op === "getSessionFileChanges" && options.path.session_id === "s",
      ),
    ).toBe(true),
  );
  fireEvent.click(range());
  fireEvent.click(screen.getByRole("option", { name: "By checkpoint" }));
  expect(
    await screen.findByRole("treeitem", { name: "new.js", selected: true }),
  ).toBeTruthy();
});

it.each([true, false])(
  "selects a checkpoint with files past an empty first page (net changes: %s)",
  async (hasNetChanges) => {
    const empty = row("task", "empty-save", 15, []);
    const legacy = { ...earlier, changed_path_count: undefined };
    setup(undefined, false, hasNetChanges, {
      newest: [empty, unrelated],
      older: [legacy, row("task", "empty-older", 2, [])],
    });
    fireEvent.click(screen.getByRole("tab", { name: "Latest task" }));
    fireEvent.click(screen.getByRole("radio", { name: "By checkpoint" }));
    await waitFor(() =>
      expect(
        screen.getByRole("region", { name: "File diff" }).textContent,
      ).toContain("+old-save"),
    );
    fireEvent.click(screen.getByRole("button", { name: "Choose checkpoint" }));
    const options = within(await screen.findByRole("listbox")).getAllByRole(
      "option",
    );
    expect(options.map((option) => option.getAttribute("aria-label"))).toEqual([
      "Step 4 · Ready for verification",
    ]);
  },
);

it("offers no file picker or jump for a task whose checkpoints have no changes", async () => {
  setup(
    {
      ...oldFile,
      checkpointId: "empty-save",
      path: "",
      files: [],
      pathCount: 0,
    },
    false,
    true,
    {
      newest: [row("task", "empty-save", 9, []), unrelated],
      older: [row("task", "also-empty", 3, [])],
    },
  );
  expect(
    await screen.findByText("This task has no checkpoints with file changes."),
  ).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Choose checkpoint" }),
  ).toBeNull();
  expect(screen.queryByRole("button", { name: "Open checkpoint" })).toBeNull();
  expect(
    bridge.request.mock.calls.some(([op]) => op === "getRunChangeDiff"),
  ).toBe(false);
  fireEvent.click(screen.getByRole("radio", { name: "All changes" }));
  expect(await screen.findByRole("treeitem", { name: "all.js" })).toBeTruthy();
});

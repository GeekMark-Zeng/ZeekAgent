// @vitest-environment jsdom
import { afterEach, beforeEach, it, expect, vi } from "vitest";
import {
  render,
  cleanup,
  screen,
  fireEvent,
  waitFor,
} from "@testing-library/react";
const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  downloadFile: vi.fn(),
  uploadFile: vi.fn(),
  openExternal: vi.fn(),
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
import { ChangesPanel } from "../../apps/studio/src/features/changes/ChangesPanel";
import { CheckpointsPanel } from "../../apps/studio/src/features/conversation/CheckpointsPanel";
import { RuntimeActivity } from "../../apps/studio/src/features/activity/RuntimeActivity";
import { PanelVisibility } from "../../apps/studio/src/features/docking/panel-visibility";
import { ClientTestContext, clientContext } from "./client-test-context";
import { translate } from "../../packages/design-system/i18n";
import { validateBody } from "../../packages/client-core/settings/schema-tools";
const t = (value: string) => translate(value, "zh-CN");
const checkpoint = {
  thread_id: "thread",
  checkpoint_ns: "",
  checkpoint_id: "checkpoint",
  graph_version: "graph",
  config_digest: `sha256:${"a".repeat(64)}`,
};
beforeEach(() =>
  bridge.request.mockImplementation(async (operation: string) => ({
    status: 200,
    headers: {},
    data:
      operation === "getRun"
        ? { id: "source", version: 10, generation: 5 }
        : operation === "getWorkingCopy"
          ? { id: "copy", version: 1, status: "ready" }
          : { items: [] },
  })),
);
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});
it("shows source file line numbers from unified diff hunks", async () => {
  const context = clientContext();
  context.api.set(
    "getWorkingCopy",
    { path: { copy_id: "copy" } },
    { id: "copy", version: 1, status: "ready" },
  );
  context.api.set(
    "getSessionFileChanges",
    { path: { session_id: "s" }, query: { limit: 200 } },
    {
      run_id: "recorded",
      revision: "revision",
      files: [{ path: "sample.ts" }],
      total: 1,
    },
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { diff: "@@ -50,2 +50,2 @@\n-old\n+new\n same" },
  });
  render(
    <ClientTestContext value={context}>
      <ChangesPanel session={{ id: "s", working_copy_id: "copy" }} />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByRole("tab", { name: t("Latest task") }));
  await waitFor(() =>
    expect(
      [
        ...screen
          .getByLabelText(t("File diff"))
          .querySelectorAll(".code-line:not(.context) .line-number"),
      ].map((node) => node.textContent),
    ).toEqual(["50", "", "", "50", "51", "51"]),
  );
  expect(bridge.request).toHaveBeenCalledWith("getRunChangeDiff", {
    path: { run_id: "recorded" },
    query: { path: "sample.ts", revision: "revision", view: "diff" },
  });
});
it("addresses working-copy reads with the contract copy_id parameter", async () => {
  render(
    <ClientTestContext value={clientContext()}>
      <ChangesPanel session={{ id: "s", working_copy_id: "copy" }} />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByRole("tab", { name: t("Latest task") }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("getWorkingCopy", {
      path: { copy_id: "copy" },
    }),
  );
  expect(bridge.request).toHaveBeenCalledWith("getSessionFileChanges", {
    path: { session_id: "s" },
    query: { limit: 200 },
  });
});
it("previews the selected checkpoint against its source run without undeclared body fields", async () => {
  const context = clientContext();
  const impact = `sha256:${"b".repeat(64)}`;
  bridge.request.mockImplementation(async (operation: string) => ({
    status: 200,
    headers: {},
    data:
      operation === "getRun"
        ? { id: "source", version: 10, generation: 5 }
        : {
            session_id: "s",
            source_run_id: "source",
            source_version: 10,
            checkpoint_generation: 2,
            checkpoint_ref: checkpoint,
            preview_id: "preview",
            impact_digest: impact,
            expires_at: new Date(Date.now() + 60000).toISOString(),
            comparison_kind: "run_baseline",
            changed_paths: ["current.ts"],
            side_effects: [
              { id: "model", normalized_action: { tool: "model_request" }, status: "succeeded" },
              { id: "command", normalized_action: { tool: "run_command" }, status: "succeeded" },
            ],
            warnings: ["Review external effects."],
          },
  }));
  context.api.set(
    "listCheckpoints",
    { path: { session_id: "s" } },
    {
      items: [
        {
          checkpoint_ref: checkpoint,
          source_run_id: "source",
          recoverable: true,
          generation: 2,
          superstep: 12,
          saved_at: "2026-11-11T14:10:21Z",
          position: "verification",
          evidence_round: 2,
          turn_number: 3,
          task_excerpt: "Verify returns on mobile.",
          outcome_counts: { passed: 17, blocked: 2 },
          changed_path_count: 1,
          changed_paths: ["src/returns.ts"],
        },
      ],
    },
  );
  render(
    <ClientTestContext value={context}>
      <CheckpointsPanel sessionId="s" />
    </ClientTestContext>,
  );
  expect(screen.getByText("Verify returns on mobile.")).toBeTruthy();
  expect(screen.getByText("src/returns.ts")).toBeTruthy();
  expect(
    screen.getByText(
      t("Verification follow-up {round}").replace("{round}", "2"),
    ),
  ).toBeTruthy();
  expect(
    screen.getByText(t("{count} passed").replace("{count}", "17")),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: t("Preview recovery") }));
  await screen.findByRole("region", { name: t("Recovery preview") });
  const body = { expected_generation: 5, checkpoint_ref: checkpoint };
  expect(bridge.request).toHaveBeenCalledWith("previewResume", {
    path: { run_id: "source" },
    headers: { "If-Match": '"10"' },
    body,
  });
  expect(validateBody("previewResume", body)).toEqual([]);
  expect(context.openAction).not.toHaveBeenCalled();
  expect(screen.getByText("Review external effects.")).toBeTruthy();
  expect(screen.getByText(t("Model request") + " · " + t("succeeded"))).toBeTruthy();
  expect(screen.getByText(t("Run command") + " · " + t("succeeded"))).toBeTruthy();
  fireEvent.click(
    screen.getByText(
      t("{count} paths differ from the baseline").replace("{count}", "1"),
    ),
  );
  expect(screen.getByText("current.ts")).toBeTruthy();
  const replayLabel = screen.getByText(t("Review replay"));
  expect(replayLabel.closest(".sr-only")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: t("Review replay") }));
  expect(
    bridge.request.mock.calls.map(([operation]) => operation),
  ).not.toContain("resumeRun");
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "resumeRun",
      options: {
        path: { run_id: "source" },
        headers: { "If-Match": '"10"' },
      },
      initial: {
        checkpoint_ref: checkpoint,
        expected_generation: 5,
        expected_version: 10,
        action: "replay",
        preview_id: "preview",
        impact_digest: impact,
      },
      lockVersion: true,
      lockedFields: expect.arrayContaining([
        "checkpoint_ref",
        "expected_generation",
        "preview_id",
        "impact_digest",
      ]),
    }),
  );
  const action = vi.mocked(context.openAction).mock.calls[0][0];
  expect(validateBody(action.operation, action.initial)).toEqual([]);
});
it("stops a process using its own nullable generation", async () => {
  const context = clientContext();
  context.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { id: "s1", active_run_id: "run" },
  );
  context.api.set(
    "listRunProcesses",
    { path: { run_id: "run" } },
    {
      items: [
        { id: "process", version: 6, generation: null, status: "running" },
      ],
    },
  );
  render(
    <ClientTestContext value={context}>
      <RuntimeActivity />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByText(/^process ·/));
  fireEvent.click(screen.getByRole("button", { name: t("Stop process") }));
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      initial: expect.objectContaining({
        expected_version: 6,
        expected_generation: null,
      }),
    }),
  );
});

it("keeps legacy checkpoints browsable and appends one older page from the same snapshot", async () => {
  const context = clientContext();
  const row = {
    source_run_id: "archived",
    generation: 1,
    checkpoint_ref: checkpoint,
    recoverable: false,
    reason: "The saved graph or configuration is incompatible.",
    superstep: 8,
  };
  const first = {
    items: [row],
    next_cursor: "next",
    snapshot_cursor: "frozen",
  };
  const next = {
    items: [
      {
        ...row,
        checkpoint_ref: { ...checkpoint, checkpoint_id: "older" },
        superstep: 2,
        position: "workflow",
        recorded_nodes: ["approve"],
        recorded_node_count: 1,
      },
    ],
    next_cursor: null,
    snapshot_cursor: "frozen",
  };
  bridge.request
    .mockResolvedValueOnce({ status: 200, headers: {}, data: first })
    .mockResolvedValueOnce({ status: 200, headers: {}, data: next });
  const panel = (visible: boolean) => (
    <ClientTestContext value={context}>
      <PanelVisibility.Provider value={visible}>
        <CheckpointsPanel sessionId="s" />
      </PanelVisibility.Provider>
    </ClientTestContext>
  );
  const view = render(panel(false));
  expect(bridge.request).not.toHaveBeenCalled();
  view.rerender(panel(true));
  expect(
    await screen.findByText(t("Step {step}").replace("{step}", "8")),
  ).toBeTruthy();
  expect(screen.getByText(t(row.reason))).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: t("Preview recovery") }),
  ).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: t("Load older checkpoints") }),
  );
  expect(
    await screen.findByText(t("Step {step}").replace("{step}", "2")),
  ).toBeTruthy();
  fireEvent.click(
    screen.getByText(
      t("Saved workflow node: {node}").replace("{node}", "approve"),
    ),
  );
  expect(screen.getByText("approve")).toBeTruthy();
  expect(
    screen.getByText(t("Step {step}").replace("{step}", "8")),
  ).toBeTruthy();
  expect(bridge.request).toHaveBeenLastCalledWith("listCheckpoints", {
    path: { session_id: "s" },
    query: { cursor: "next", snapshot_cursor: "frozen" },
  });
  expect(
    screen.queryByRole("button", { name: t("Load older checkpoints") }),
  ).toBeNull();
});

it("rejects a recovery preview for a different saved generation before offering replay", async () => {
  const context = clientContext();
  context.api.set(
    "listCheckpoints",
    { path: { session_id: "s" } },
    {
      items: [
        {
          source_run_id: "source",
          generation: 2,
          checkpoint_ref: checkpoint,
          recoverable: true,
          superstep: 1,
        },
      ],
    },
  );
  bridge.request
    .mockResolvedValueOnce({
      status: 200,
      headers: {},
      data: { id: "source", generation: 5, version: 10 },
    })
    .mockResolvedValueOnce({
      status: 200,
      headers: {},
      data: {
        source_run_id: "source",
        session_id: "s",
        source_version: 10,
        checkpoint_generation: 4,
        checkpoint_ref: checkpoint,
        preview_id: "other",
        impact_digest: `sha256:${"a".repeat(64)}`,
      },
    });
  render(
    <ClientTestContext value={context}>
      <CheckpointsPanel sessionId="s" />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByRole("button", { name: t("Preview recovery") }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    t("The recovery preview no longer matches this checkpoint."),
  );
  expect(screen.queryByRole("button", { name: t("Review replay") })).toBeNull();
  expect(context.openAction).not.toHaveBeenCalled();
});

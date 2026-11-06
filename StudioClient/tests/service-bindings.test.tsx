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
vi.mock("../src/bridge/channel-client", () => bridge);
import { ChangesPanel } from "../src/features/changes/ChangesPanel";
import { RunAuxiliaryPanel } from "../src/features/conversation/RunAuxiliaryPanel";
import { ClientTestContext, clientContext } from "./client-test-context";
import { translate } from "../src/i18n";
import { validateBody } from "../src/contracts/schema-tools";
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
    ).toEqual(["50", "50", "51"]),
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
        },
      ],
    },
  );
  render(
    <ClientTestContext value={context}>
      <RunAuxiliaryPanel
        tab="Checkpoints"
        session={{ id: "s" }}
        run={{ id: "current", version: 3, generation: 1 }}
      />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByRole("button", { name: t("Preview replay") }));
  await waitFor(() =>
    expect(context.openAction).toHaveBeenCalledWith(
      expect.objectContaining({
        operation: "previewResume",
        options: {
          path: { run_id: "source" },
          headers: { "If-Match": '"10"' },
        },
        initial: { checkpoint_ref: checkpoint, expected_generation: 5 },
      }),
    ),
  );
  const action = vi.mocked(context.openAction).mock.calls[0][0];
  expect(validateBody(action.operation, action.initial)).toEqual([]);
});
it("stops a process using its own nullable generation", async () => {
  const context = clientContext();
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
      <RunAuxiliaryPanel
        tab="Processes"
        session={{ id: "s" }}
        run={{ id: "run", generation: 5 }}
      />
    </ClientTestContext>,
  );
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

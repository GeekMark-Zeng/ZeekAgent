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
import { OutputDrawer } from "../src/features/conversation/OutputDrawer";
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
        : { items: [] },
  })),
);
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});
it("addresses working-copy reads with the contract copy_id parameter", async () => {
  render(
    <ClientTestContext value={clientContext()}>
      <ChangesPanel session={{ id: "s", working_copy_id: "copy" }} />
    </ClientTestContext>,
  );
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("getWorkingCopy", {
      path: { copy_id: "copy" },
    }),
  );
  expect(bridge.request).toHaveBeenCalledWith("listChangeSets", {
    path: { copy_id: "copy" },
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
      <OutputDrawer
        session={{ id: "s" }}
        run={{ id: "current", version: 3, generation: 1 }}
        events={[]}
        streamState="connected"
      />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByRole("tab", { name: t("Checkpoints") }));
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
      <OutputDrawer
        session={{ id: "s" }}
        run={{ id: "run", generation: 5 }}
        events={[]}
        streamState="connected"
      />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByRole("tab", { name: t("Processes") }));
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

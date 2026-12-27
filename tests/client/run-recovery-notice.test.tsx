// @vitest-environment jsdom
import { useState, type ReactNode } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ConversationPage } from "../../apps/studio/src/features/conversation/ConversationPage";
import { RunRecoveryNotice } from "../../apps/studio/src/features/conversation/RunRecoveryNotice";
import { ActionDialog } from "../../apps/studio/src/features/shared/ActionDialog";
import {
  RecoveryOperationDetail,
  type OperationSource,
} from "../../apps/studio/src/features/shared/OperationRecovery";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { ActionDialog as DialogState } from "../../apps/studio/src/state/client-context";

const bridge = vi.hoisted(() => ({ uploadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({ panels }: { panels: { conversation: ReactNode } }) =>
    panels.conversation,
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

const path = { session_id: "s1", run_id: "r1" };
const first = { path, query: { limit: 50 } };
const reference = {
  id: "op1",
  version: 3,
  generation: 1,
  action_digest: "sha256:" + "a".repeat(64),
  tool: "write_file",
  created_at: "2026-11-23T00:00:00Z",
};
const operation = {
  ...reference,
  status: "unknown",
  run_id: "r1",
  normalized_action: { tool: "write_file", arguments: { key: "before" } },
  target: { path: "packing.txt" },
};
const epoch = "original";
const source: OperationSource = {
  kind: "operation",
  id: reference.id,
  version: reference.version,
  runId: "r1",
  generation: reference.generation,
  digest: reference.action_digest,
  databaseEpoch: epoch,
};
const exact = {
  path: { ...path, operation_id: reference.id },
  query: {
    generation: 1,
    version: 3,
    action_digest: reference.action_digest,
    database_epoch: epoch,
  },
};
const page = {
  database_epoch: epoch,
  items: [reference],
  next_cursor: null as string | null,
};
const run = {
  id: "r1",
  version: 4,
  generation: 2,
  checkpoint_sync: "confirmed",
  checkpoint_ref: { checkpoint_id: "c1" },
};

it("explains an unconfirmed model response without enabling resume", () => {
  const client = context();
  client.api.set("listRunUnknownOperations", first, page);
  const reason = "The provider returned an HTTP error. Check the model request before continuing.";
  render(<PreferencesProvider><ClientTestContext value={client}>
    <RunRecoveryNotice sessionId="s1" run={{ ...run, reason }} />
  </ClientTestContext></PreferencesProvider>);
  expect(screen.getByRole("alert").textContent).toContain(reason);
  expect((screen.getByRole("button", { name: "Resume run" }) as HTMLButtonElement).disabled).toBe(true);
});

it.each(["succeeded", "recovery_required"])(
  "opens the original operation beside a newer %s run",
  async (status) => {
    const client = context();
    client.api.set(
      "getSession",
      { path: { session_id: "s1" } },
      {
        id: "s1",
        active_run_id: "newer",
        workspace_id: "workspace",
      },
    );
    client.api.set(
      "getRun",
      { path: { run_id: "newer" } },
      {
        id: "newer",
        status,
        version: 4,
        generation: 1,
      },
    );
    client.api.set(
      "listRunUnknownOperations",
      {
        path: { session_id: "s1", run_id: "newer" },
        query: { limit: 50 },
      },
      { ...page, items: [{ ...reference, id: "another", tool: "edit_file" }] },
    );
    client.api.set("getRunUnknownOperation", exact, operation);
    render(
      <PreferencesProvider>
        <ClientTestContext
          value={{
            ...client,
            conversationSource: { ...source, sessionId: "s1" },
          }}
        >
          <ConversationPage />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    expect(await screen.findByText("packing.txt")).toBeTruthy();
    expect(document.activeElement).toBe(
      screen.getByRole("region", { name: "Referenced operation" }),
    );
    expect(Boolean(screen.queryByRole("button", { name: /Edit file/ }))).toBe(
      status === "recovery_required",
    );
    expect(screen.queryByRole("button", { name: /Write file/ })).toBeNull();
    expect(client.openAction).not.toHaveBeenCalled();
    fireEvent.click(
      screen.getByRole("button", { name: "Close referenced result" }),
    );
    expect(client.selectSession).toHaveBeenCalledWith("s1");
  },
);

it("keeps the opened original action while the session and recovery run finish loading", async () => {
  const client = context();
  client.api.set("getRunUnknownOperation", exact, operation);
  render(
    <PreferencesProvider>
      <ClientTestContext
        value={{
          ...client,
          conversationSource: { ...source, sessionId: "s1" },
        }}
      >
        <ConversationPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(await screen.findByText("Recorded action"));
  expect(await screen.findByText(/"before"/)).toBeTruthy();
  act(() => {
    client.api.set(
      "getSession",
      { path: { session_id: "s1" } },
      {
        id: "s1",
        active_run_id: "r1",
        workspace_id: "workspace",
      },
    );
    client.api.set(
      "getRun",
      { path: { run_id: "r1" } },
      { ...run, status: "recovery_required" },
    );
    client.api.set("listRunUnknownOperations", first, page);
  });
  await screen.findByRole("region", { name: "Recovery required" });
  expect(screen.getByText(/"before"/)).toBeTruthy();
  expect(
    screen.getAllByRole("region", { name: "Referenced operation" }),
  ).toHaveLength(1);
});

function context() {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  return clientContext({ connected: false });
}

it("opens the original action before requesting versioned reconciliation with explicit evidence and outcome", async () => {
  const client = context();
  client.api.set("listRunUnknownOperations", first, page);
  client.api.set("getRunUnknownOperation", exact, operation);
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <RunRecoveryNotice sessionId="s1" run={run} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByRole<HTMLButtonElement>("button", { name: "Resume run" })
      .disabled,
  ).toBe(true);
  expect(screen.queryByText("packing.txt")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Write file/ }));
  expect(client.selectSession).toHaveBeenCalledWith("s1", source);
  view.rerender(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <RunRecoveryNotice sessionId="s1" run={run} source={source} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(await screen.findByText("packing.txt")).toBeTruthy();
  expect(
    screen.getAllByRole("region", { name: "Referenced operation" }),
  ).toHaveLength(1);
  expect(screen.queryByRole("button", { name: /Write file/ })).toBeNull();
  expect(screen.getByText("Resume run", { selector: "button" })).toBe(
    screen.getByRole("button", { name: "Resume run" }),
  );
  expect(
    screen.getByRole("button", { name: "Back to pending operations" }),
  ).toBeTruthy();
  bridge.uploadFile.mockResolvedValue({ data: { id: "evidence" } });
  fireEvent.click(
    screen.getByRole("button", { name: "Attach evidence and reconcile" }),
  );
  await waitFor(() =>
    expect(client.openAction).toHaveBeenCalledWith(
      expect.objectContaining({
        operation: "resolveOperation",
        options: {
          path: { operation_id: "op1" },
          headers: { "If-Match": '"3"' },
        },
        initial: expect.objectContaining({
          expected_version: 3,
          action_digest: reference.action_digest,
          evidence_artifact_ids: ["evidence"],
          database_epoch: epoch,
          outcome: "",
        }),
        lockVersion: true,
        lockedFields: ["expected_version", "action_digest", "database_epoch"],
      }),
    ),
  );
  expect(bridge.uploadFile).toHaveBeenCalledWith("evidence", "s1");
  fireEvent.click(
    screen.getByRole("button", { name: "Back to pending operations" }),
  );
  expect(client.selectSession).toHaveBeenLastCalledWith("s1");
});

it.each(["pending", "settled", "restored"])(
  "returns keyboard focus after reviewing a %s operation",
  (status) => {
    const client = context();
    const other = { ...reference, id: "different", tool: "edit_file" };
    client.api.set("listRunUnknownOperations", first, {
      ...page,
      items: [other, reference],
    });
    client.api.set("getRunUnknownOperation", exact, operation);
    const notice = (selected?: OperationSource) => (
      <PreferencesProvider>
        <ClientTestContext value={client}>
          <RunRecoveryNotice sessionId="s1" run={run} source={selected} />
        </ClientTestContext>
      </PreferencesProvider>
    );
    const view = render(notice(source));
    fireEvent.click(
      screen.getByRole("button", { name: "Back to pending operations" }),
    );
    if (status === "settled") {
      act(() =>
        client.api.set("listRunUnknownOperations", first, {
          ...page,
          items: [other],
        }),
      );
    } else if (status === "restored") {
      act(() =>
        client.api.set("listRunUnknownOperations", first, {
          ...page,
          database_epoch: "restored",
        }),
      );
    }
    view.rerender(notice());
    const expected =
      status === "pending"
        ? screen.getByRole("button", { name: /Write file/ })
        : screen.getByRole("region", { name: "Recovery required" });
    expect(document.activeElement).toBe(expected);
    expect(client.openAction).not.toHaveBeenCalled();
  },
);

it("keeps resume disabled on later pages until a fresh first page confirms all unknown effects were reconciled", () => {
  const client = context();
  client.api.set("listRunUnknownOperations", first, {
    ...page,
    next_cursor: "next",
  });
  const second = { path, query: { limit: 50, cursor: "next" } };
  client.api.set("listRunUnknownOperations", second, {
    ...page,
    items: [{ ...reference, id: "op2", tool: "edit_file" }],
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <RunRecoveryNotice sessionId="s1" run={run} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const resume = screen.getByRole<HTMLButtonElement>("button", {
    name: "Resume run",
  });
  expect(resume.disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(screen.getByRole("button", { name: /Edit file/ })).toBeTruthy();
  act(() =>
    client.api.set("listRunUnknownOperations", second, { ...page, items: [] }),
  );
  expect(resume.disabled).toBe(true);
  act(() =>
    client.api.set("listRunUnknownOperations", first, { ...page, items: [] }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Previous page" }));
  expect(resume.disabled).toBe(false);
  expect(
    screen.getByText(
      "Resume from the confirmed checkpoint to continue this run.",
    ),
  ).toBeTruthy();
  fireEvent.click(resume);
  expect(client.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "resumeRun",
      presentation: "confirmed-checkpoint",
      lockVersion: true,
      initial: {
        expected_version: 4,
        expected_generation: 2,
        action: "continue",
        checkpoint_ref: { checkpoint_id: "c1" },
      },
    }),
  );
});

it("confirms only the reviewed checkpoint and keeps its identity on retry", async () => {
  const client = context();
  const checkpoint = {
    thread_id: "thread-1",
    checkpoint_ns: "",
    checkpoint_id: "packing-checkpoint",
    graph_version: "graph-2",
    config_digest: "sha256:" + "a".repeat(64),
  };
  const body = {
    expected_version: 4,
    expected_generation: 2,
    action: "continue",
    checkpoint_ref: checkpoint,
  };
  const mutate = vi
    .spyOn(client.api, "mutate")
    .mockRejectedValueOnce(new Error("Connection interrupted"))
    .mockResolvedValueOnce({
      data: { run_id: "r1" },
      headers: {},
      status: 202,
    });
  client.api.set("listRunUnknownOperations", first, { ...page, items: [] });
  client.api.set("getRunUnknownOperation", exact, {
    ...operation,
    status: "failed",
  });
  function ReviewedSession() {
    const [dialog, openAction] = useState<DialogState | null>(null);
    const [pinned, showSource] = useState<OperationSource | undefined>(source);
    return (
      <ClientTestContext
        value={{
          ...client,
          connected: true,
          dialog,
          openAction,
          selectSession: (_id, next) =>
            showSource(next?.kind === "operation" ? next : undefined),
          closeDialog: () => {
            client.closeDialog();
            openAction(null);
          },
        }}
      >
        <RunRecoveryNotice
          sessionId="s1"
          run={{ ...run, checkpoint_ref: checkpoint }}
          source={pinned}
        />
        <ActionDialog />
      </ClientTestContext>
    );
  }
  render(
    <PreferencesProvider>
      <ReviewedSession />
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Resume run" }));
  expect(screen.getByText("packing-checkpoint")).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("spinbutton")).toBeNull();
  const submit = screen.getByRole("button", {
    name: "Continue from checkpoint",
  });
  fireEvent.click(submit);
  await screen.findByText("Connection interrupted");
  expect(
    screen.getByRole("region", { name: "Referenced operation" }),
  ).toBeTruthy();
  fireEvent.click(submit);
  await waitFor(() => expect(client.closeDialog).toHaveBeenCalledTimes(1));
  const attempts = mutate.mock.calls.map(([, options]) => options);
  expect(attempts).toHaveLength(2);
  expect(attempts[0]).toEqual(attempts[1]);
  expect(attempts[0]).toMatchObject({
    path: { run_id: "r1" },
    headers: { "If-Match": '"4"' },
    body,
  });
  expect(attempts[0]?.requestId).toBeTruthy();
  expect(
    screen.queryByRole("region", { name: "Referenced operation" }),
  ).toBeNull();
});

it("explains a missing checkpoint after all unknown operations have been reviewed", () => {
  const client = context();
  client.api.set("listRunUnknownOperations", first, { ...page, items: [] });
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <RunRecoveryNotice
          sessionId="s1"
          run={{ ...run, checkpoint_sync: "unverified" }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByText("A confirmed checkpoint is required to resume this run."),
  ).toBeTruthy();
  expect(
    screen.getByRole<HTMLButtonElement>("button", { name: "Resume run" })
      .disabled,
  ).toBe(true);
});

it.each([
  [
    { has_running_operations: true },
    {},
    "Waiting for the running operation to finish.",
  ],
  [
    {},
    { pending_approval_ids: ["approval"] },
    "Resolve pending approvals before resuming this run.",
  ],
] as const)(
  "keeps recovery unavailable while a native continuation blocker remains",
  (active, update, message) => {
    const client = context();
    client.api.set("listRunUnknownOperations", first, {
      ...page,
      items: [],
      ...active,
    });
    render(
      <PreferencesProvider>
        <ClientTestContext value={client}>
          <RunRecoveryNotice sessionId="s1" run={{ ...run, ...update }} />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    expect(
      screen.getByRole<HTMLButtonElement>("button", { name: "Resume run" })
        .disabled,
    ).toBe(true);
    expect(screen.getByText(message)).toBeTruthy();
  },
);

it("withdraws the evidence action if the referenced effect changes while the file picker is open", async () => {
  const client = context();
  client.api.set("getRunUnknownOperation", exact, operation);
  let complete!: (result: unknown) => void;
  bridge.uploadFile.mockImplementation(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <RecoveryOperationDetail sessionId="s1" source={source} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const panel = screen.getByRole("region", { name: "Referenced operation" });
  expect(document.activeElement).toBe(panel);
  fireEvent.click(
    screen.getByRole("button", { name: "Attach evidence and reconcile" }),
  );
  act(() =>
    client.api.set("getRunUnknownOperation", exact, {
      ...operation,
      version: 4,
      status: "failed",
    }),
  );
  expect(screen.queryByText("packing.txt")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Attach evidence and reconcile" }),
  ).toBeNull();
  await act(async () => complete({ data: { id: "unused-evidence" } }));
  expect(client.openAction).not.toHaveBeenCalled();
});

// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  TaskControls,
  WorkspaceCoordination,
} from "../../apps/studio/src/features/hyperagent/TaskControls";
import { TaskDetail } from "../../apps/studio/src/features/hyperagent/WorkItemQueue";
import { WorkspaceExecution } from "../../apps/studio/src/features/hyperagent/WorkspaceExecution";
import { ReceivedInstructions } from "../../apps/studio/src/features/hyperagent/ReceivedInstructions";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { translate } from "../../packages/design-system/i18n";
import { useQuery } from "../../apps/studio/src/state/queries";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  delete window.zeekDesktop;
  localStorage.clear();
  vi.resetAllMocks();
});

it("loads received instructions on expansion and opens the exact workspace message", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({language: "en"}));
  const client = clientContext();
  bridge.request.mockResolvedValue({status: 200, headers: {}, data: {items: [{
    id: "receipt", text: "Check the invoice marker.", message_id: "message",
    message_version: 2, message_digest: "digest", delivered_at: "2026-11-21T08:00:00Z",
  }]}});
  render(<PreferencesProvider><ClientTestContext value={client}>
    <ReceivedInstructions task={task} />
  </ClientTestContext></PreferencesProvider>);
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", {name: "Received instructions"}));
  await screen.findByText("Check the invoice marker.");
  fireEvent.click(screen.getByRole("button", {name: "Open original instruction"}));
  expect(client.selectWorkspace).toHaveBeenCalledWith("space");
  expect(client.selectSession).toHaveBeenCalledWith("session", {
    kind: "message", role: "coordinator", id: "message", version: 2, digest: "digest",
  });
});

it("opens the selected pending effect in the original session without fetching action arguments in the queue", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext();
  const digest = "sha256:" + "a".repeat(64);
  const row = {
    id: "unknown-write", version: 4, generation: 1, action_digest: digest, tool: "write_file",
    created_at: "2026-11-23T00:00:00Z",
  };
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: {
    items: [row], database_epoch: "original-database", next_cursor: null,
  } });
  render(<PreferencesProvider><ClientTestContext value={client}>
    <WorkspaceExecution task={{ workspace_id: "stock", session_id: "original", run_id: "earlier", execution: {
      generation: 2, has_unknown_operations: true,
    } }} />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: /Write file/i }));
  expect(client.selectWorkspace).toHaveBeenCalledWith("stock");
  expect(client.selectSession).toHaveBeenCalledWith("original", {
    kind: "operation", runId: "earlier", id: row.id, generation: 1, version: 4, digest, databaseEpoch: "original-database",
  });
  expect(bridge.request.mock.calls.map(([operation]) => operation)).toEqual(["listRunUnknownOperations"]);
});

const task = {
  id: "item",
  objective_id: "objective",
  version: 4,
  control_epoch: 1,
  management_state: "managed",
  intent: "active",
  objective_intent: "active",
  workspace_id: "space",
  session_id: "session",
  run_id: "run",
  run_permission: "workspace_readonly",
  state: "dispatched",
  activity: "waiting_input",
};
const run = {
  id: "run",
  session_id: "session",
  execution_limit: {
    work_item_id: "item",
    permission_level: "workspace_readonly",
  },
};

it("shows the recorded Run limit after its coordination ended", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockResolvedValue({
    status: 200, headers: {}, data: { ...task, objective_intent: "stopped", run_permission: null },
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <WorkspaceCoordination run={{ ...run, execution_limit_ref: "limit", execution_limit: {
      ...run.execution_limit, id: "limit",
    } }} />
  </ClientTestContext></PreferencesProvider>);
  expect(await screen.findByText("Coordination stopped")).toBeTruthy();
  expect(screen.getByText("Recorded Run limit")).toBeTruthy();
  expect(screen.queryByText("Permission needs review")).toBeNull();
});

it("summarizes a single passed acceptance check without repeating the completed verdict", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <WorkspaceExecution task={{ ...task, execution: {
      generation: 1, delivery: { verification_status: "completed" },
      checks: [{ name: "acceptance", status: "passed", required: true }],
    } }} />
  </ClientTestContext></PreferencesProvider>);
  expect(screen.getByText("Task acceptance")).toBeTruthy();
  expect(screen.getByText("Passed")).toBeTruthy();
  expect(screen.queryByText("Verification completed")).toBeNull();
});

it("starts only the selected deferred work item using its observed version", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockResolvedValue({
    status: 200, headers: {}, data: { database_epoch: "epoch", enabled: true },
  });
  const deferred = {
    ...task,
    session_id: null,
    run_id: null,
    state: "optional_deferred",
    activity: "optional_deferred",
  };
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext({})}>
        <TaskControls task={deferred} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const start = await screen.findByRole("button", { name: "Start optional work" });
  await waitFor(() => expect((start as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(start);
  await waitFor(() => {
    const request = bridge.request.mock.calls.find(([operation]) => operation === "resumeHyperTask");
    expect(request?.[1]).toMatchObject({
      path: { task_id: "item" }, headers: { "If-Match": '"4"' },
      body: { objective_id: "objective", database_epoch: "epoch" },
    });
  });
});

it("withholds queue controls for a task detail belonging to another objective", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async op => ({ status: 200, headers: {},
    data: op === "getHyperTask" ? { ...task, objective_id: "other" } : { items: [] } }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <TaskDetail row={task} goal={task.objective_id} />
  </ClientTestContext></PreferencesProvider>);
  expect(await screen.findByText("Source unavailable")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Open workspace conversation" })).toBeNull();
  expect(bridge.request.mock.calls.map(([op]) => op)).toEqual(["getHyperTask"]);
});

it("opens only the active browser belonging to the work item's run and generation", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext();
  const target = { id: "a".repeat(48), run_id: "run", session_id: "session", generation: 2,
    entry_path: "ledger.html", title: "Ledger", control: "automatic", viewport: { width: 800, height: 600 } };
  window.zeekDesktop = { browser: {
    state: async () => ({ executions: [target,
      { ...target, id: "b".repeat(48), generation: 1, title: "Previous generation" },
      { ...target, id: "c".repeat(48), run_id: "elsewhere", title: "Other task" },
      { ...target, id: "d".repeat(48), session_id: "private", title: "Other session" },
    ] }),
    onChanged: () => () => {},
  } } as never;
  render(<PreferencesProvider><ClientTestContext value={client}>
    <WorkspaceExecution task={{ ...task, execution: { generation: 2 } }} />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: /Live browser.*Ledger/i }));
  expect(screen.getAllByRole("button", { name: /Live browser/i })).toHaveLength(1);
  expect(client.selectWorkspace).toHaveBeenCalledWith("space");
  expect(client.selectSession).toHaveBeenCalledWith("session", {
    kind: "browser_execution", id: target.id, runId: "run", generation: 2,
  });
});

it.each(["available", "withdrawn"])("resolves a received file against its %s grant on click", async state => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext();
  const detail = { ...task, dependency_count: 1 };
  const handoff = { id: "grant", path: "src/schema.ts", digest: "digest", publication_version: 2 };
  bridge.request.mockImplementation(async (op, options) => {
    let data: Record<string, unknown> = { items: [] };
    if (op === "getHyperTask") data = detail;
    if (op === "listHyperTaskDependencies") {
      data = { items: [{ id: "edge", required_result: "Schema", state: "read", handoff }] };
    }
    if (op === "getHyperHandoffFileSource") {
      expect(options.path).toEqual({ task_id: "item", handoff_id: "grant" });
      expect(options.query).toEqual({ objective_id: "objective" });
      if (state === "withdrawn") throw new Error("The file handoff is no longer available.");
      data = {
        workspace_id: "producer", session_id: "original-session", run_id: "previous-run",
        generation: 1, message_id: "final", path: handoff.path, digest: handoff.digest, revalidated: true,
      };
    }
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={client}>
    <TaskDetail row={detail} goal="objective" />
  </ClientTestContext></PreferencesProvider>);
  const link = await screen.findByRole("button", { name: /src\/schema\.ts/ });
  expect(bridge.request.mock.calls.some(([op]) => op === "getHyperHandoffFileSource")).toBe(false);
  fireEvent.click(link);
  if (state === "withdrawn") {
    expect((await screen.findByRole("alert")).textContent).toBe("The file handoff is no longer available.");
    expect(client.selectWorkspace).not.toHaveBeenCalled();
    expect(client.selectSession).not.toHaveBeenCalled();
    return;
  }
  await waitFor(() => expect(client.selectWorkspace).toHaveBeenCalledWith("producer"));
  expect(client.selectSession).toHaveBeenCalledWith("original-session", {
    kind: "delivery_file", id: "final", runId: "previous-run", generation: 1,
    path: handoff.path, digest: handoff.digest, revalidated: true,
  });
});

it("shows the localized provider failure and its original checkpoint after a global stop", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  const reason = "The provider rejected the request parameters. Check the protocol and model capabilities or limits.";
  const detail = {
    ...task, state: "stopped", objective_intent: "stopped", activity: "execution_failed",
    execution: { generation: 2, reason, checkpoint_id: "packing-checkpoint" },
  };
  bridge.request.mockImplementation(async op => ({
    status: 200, headers: {}, data: op === "getHyperTask" ? detail : { items: [] },
  }));
  const client = clientContext();
  render(<PreferencesProvider><ClientTestContext value={client}>
    <TaskDetail row={detail} goal={task.objective_id} />
  </ClientTestContext></PreferencesProvider>);
  const translated = translate(reason, "zh-CN");
  expect(translated).not.toBe(reason);
  await screen.findByText(translated);
  fireEvent.click(screen.getByRole("button", { name: translate("Open checkpoint", "zh-CN") }));
  expect(client.selectWorkspace).toHaveBeenCalledWith("space");
  expect(client.selectSession).toHaveBeenCalledWith("session", {
    kind: "checkpoint", id: "packing-checkpoint", runId: "run", generation: 2,
  });
});

it("shows the recorded model without a future run or a permission warning for settled stopped work", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const detail = {
    ...task, objective_intent: "stopped", state: "stopped", activity: "execution_finished", run_permission: null,
    settings_revision: 2, current_model_ref: "local/recorded", requested_settings: { model_ref: "local/next" },
  };
  bridge.request.mockImplementation(async op => ({
    status: 200, headers: {}, data: op === "getHyperTask" ? detail : { items: [] },
  }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <TaskDetail row={detail} goal={task.objective_id} />
  </ClientTestContext></PreferencesProvider>);
  await screen.findByText("local/recorded");
  expect(screen.queryByText("Permission needs review")).toBeNull();
  expect(screen.queryByText("Next Run model")).toBeNull();
  expect(screen.queryByText("local/next")).toBeNull();
});

it("shows when an item became ready and changes its queue priority without starting it", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const queued = {
    ...task, session_id: null, run_id: null, state: "ready", activity: "waiting_capacity",
    permission_ceiling: "workspace_readonly", ready_since: "2026-11-22T06:45:00Z",
  };
  let priority = "normal";
  let version = queued.version;
  function ObjectiveVersion() {
    const objective = useQuery("getHyperObjective", { path: { objective_id: task.objective_id } });
    return <output aria-label="Observed objective version">{String(objective.row.version ?? "")}</output>;
  }
  bridge.request.mockImplementation(async (operation, options) => {
    let data: Record<string, unknown> = { items: [] };
    if (operation === "getHyperAgent") data = { database_epoch: "database" };
    if (operation === "getHyperTask") data = { ...queued, priority, version };
    if (operation === "getHyperObjective") data = { id: task.objective_id, version };
    if (operation === "setHyperTaskPriority") {
      expect(options.path).toEqual({ task_id: "item" });
      expect(options.headers["If-Match"]).toBe(`"${version}"`);
      expect(options.headers["Idempotency-Key"]).toBeTruthy();
      expect(options.body).toEqual({
        objective_id: "objective", database_epoch: "database",
        priority: priority === "normal" ? "urgent" : "normal",
      });
      priority = options.body.priority;
      data = { objective_id: "objective", task_id: "item", priority, version: ++version };
    }
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext({})}>
    <ObjectiveVersion />
    <TaskDetail row={queued} goal="objective" />
  </ClientTestContext></PreferencesProvider>);
  const toggle = await screen.findByRole("button", { name: "Prioritize", pressed: false });
  expect(screen.getByText("Ready since").parentElement?.querySelector("time")?.dateTime).toBe(queued.ready_since);
  fireEvent.click(toggle);
  fireEvent.click(await screen.findByRole("button", { name: "Prioritize", pressed: true }));
  await screen.findByRole("button", { name: "Prioritize", pressed: false });
  await waitFor(() => expect(screen.getByLabelText("Observed objective version").textContent).toBe("6"));
  expect(bridge.request.mock.calls.filter(([op]) => op === "setHyperTaskPriority")).toHaveLength(2);
  expect(screen.queryByText("Open workspace conversation")).toBeNull();
});

it("asks for a fresh stop confirmation when the bound execution changes", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { database_epoch: "epoch" },
  });
  const client = clientContext({});
  const view = (value: typeof task) => (
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <TaskControls task={value} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const page = render(view(task));
  const stop = await screen.findByRole("button", { name: "Stop task" });
  await waitFor(() => expect((stop as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(stop);
  expect(screen.getByRole("button", { name: "Confirm stop" })).toBeTruthy();
  page.rerender(view({ ...task, version: 5, run_id: "replacement" }));
  expect(screen.queryByRole("button", { name: "Confirm stop" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Stop task" }));
  expect(screen.getByRole("button", { name: "Confirm stop" })).toBeTruthy();
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "stopHyperTask",
    ),
  ).toHaveLength(0);
});

it("shows the saved ceiling on a private retry without offering work-item controls", async () => {
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { ...task, management_state: "detached" },
  });
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext({})}>
        <WorkspaceCoordination
          run={{
            ...run,
            id: "private",
            retry_of_run_id: run.id,
            execution_limit_ref: "limit",
            execution_limit: { ...run.execution_limit, id: "limit" },
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await screen.findByText("Detached from HyperAgent");
  expect(screen.getByText("Recorded Run limit")).toBeTruthy();
  expect(screen.getByText("Workspace read-only")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Stop task" })).toBeNull();
});

it.each(["objective", "workspace"])(
  "detaches only the bound work item from the %s view",
  async (surface) => {
    let released = false;
    bridge.request.mockImplementation(async (op) => {
      if (op === "getHyperAgent")
        return { status: 200, headers: {}, data: { database_epoch: "epoch" } };
      if (op === "getHyperTask")
        return {
          status: 200,
          headers: {},
          data: released
            ? {
                ...task,
                version: 5,
                management_state: "detached",
                state: "detached",
                activity: "detached",
              }
            : task,
        };
      if (op === "detachHyperTask") {
        released = true;
        return {
          status: 202,
          headers: {},
          data: {
            objective_id: task.objective_id,
            task_id: task.id,
            version: 5,
          },
        };
      }
      return { status: 200, headers: {}, data: { items: [] } };
    });
    localStorage.setItem(
      "zeek-studio-appearance",
      JSON.stringify({ language: "en" }),
    );
    render(
      <PreferencesProvider>
        <ClientTestContext value={clientContext({ workspaceId: "unrelated" })}>
          {surface === "objective" ? (
            <TaskDetail row={task} goal="objective" />
          ) : (
            <WorkspaceCoordination run={run} />
          )}
        </ClientTestContext>
      </PreferencesProvider>,
    );
    if (surface === "workspace")
      fireEvent.click(await screen.findByText("Managed by HyperAgent"));
    expect(await screen.findByText("Workspace read-only")).toBeTruthy();
    fireEvent.click(
      await screen.findByRole("button", { name: "Detach from HyperAgent" }),
    );
    expect(
      bridge.request.mock.calls.filter(([op]) => op === "detachHyperTask"),
    ).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Confirm detach" }));
    await waitFor(() =>
      expect(bridge.request).toHaveBeenCalledWith("detachHyperTask", {
        path: { task_id: "item" },
        headers: { "If-Match": '"4"', "Idempotency-Key": expect.any(String) },
        body: {
          database_epoch: "epoch",
          objective_id: "objective",
          ...(surface === "workspace"
            ? { session_id: "session", run_id: "run" }
            : {}),
        },
      }),
    );
    await screen.findByText("Detached from HyperAgent");
    expect(
      screen.queryByRole("button", { name: "Resume follow-up" }),
    ).toBeNull();
    expect(screen.getByText("Workspace read-only")).toBeTruthy();
  },
);

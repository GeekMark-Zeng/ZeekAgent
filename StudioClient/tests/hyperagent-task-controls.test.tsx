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
} from "../src/features/hyperagent/TaskControls";
import { TaskDetail } from "../src/features/hyperagent/WorkItemQueue";
import { ReceivedInstructions } from "../src/features/hyperagent/ReceivedInstructions";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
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

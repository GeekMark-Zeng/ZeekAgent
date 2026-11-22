// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../src/features/hyperagent/HyperAgentPage";
import { WorkItemQueue } from "../src/features/hyperagent/WorkItemQueue";
import { WorkspaceTargets } from "../src/features/hyperagent/WorkspaceTargets";
import { PreferencesProvider } from "../src/preferences";
import { EventRefresh } from "../src/state/event-refresh";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
  vi.resetAllMocks();
});

it("keeps the registered recipient visible and discloses its path and original assignment actions", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <WorkspaceTargets
          rows={[
            {
              id: "a",
              state: "registered",
              outcome: "Verify the release",
              workspace: { name: "Atlas", root_path: "C:/Atlas" },
              instruction_received: false,
              answer_text: "1",
            },
          ]}
          enabled
          choose={vi.fn()}
          adoptionScope={{ objective: "goal", epoch: "epoch" }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const summary = screen.getByText("Atlas").closest("summary");
  expect(summary?.textContent).toContain("Verify the release");
  expect(summary?.textContent).toContain("Work item registered");
  expect(
    screen.queryByRole("button", { name: "Continue an existing task" }),
  ).toBeNull();
  fireEvent.click(summary!);
  expect((await screen.findByText("C:/Atlas")).closest("details")?.open).toBe(
    true,
  );
  expect(
    screen.getByRole("button", { name: "Continue an existing task" }),
  ).toBeTruthy();
});

it("shows shared slots in dispatch settings and explains how a smaller window drains", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async (op) => ({
    status: 200, headers: {}, data: op === "getHyperAgent" ? {
      database_epoch: "test", config_revision: 2, max_active_work_items: 3, dispatch_enabled: true,
      capacity: { service_limit: 5, managed_limit: 3, foreground_active: 2, managed_executing: 2,
        managed_reserved: 1, available: 0 },
    } : { items: [] },
  }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Dispatch settings" }));
  const dialog = within(await screen.findByRole("dialog", { name: "Dispatch settings" }));
  const slots = within(dialog.getByRole("region", { name: "Shared execution slots" }));
  expect(slots.getByRole("meter").getAttribute("aria-valuenow")).toBe("5");
  expect(slots.getByText("Ordinary sessions").nextElementSibling?.textContent).toBe("2");
  expect(slots.getByText("Managed work").nextElementSibling?.textContent).toBe("2");
  expect(slots.getByText("Reserved").nextElementSibling?.textContent).toBe("1");
  expect(slots.getByText("Available for dispatch").nextElementSibling?.textContent).toBe("0");
  fireEvent.change(dialog.getByRole("textbox", { name: "Maximum active work items" }), { target: { value: "1" } });
  expect(dialog.getByText("2 active slots will finish above the new limit.")).toBeTruthy();
  expect(slots.getByRole("meter").getAttribute("aria-valuenow")).toBe("5");
});

it("counts only the visible page of a larger queue and filters on the selected activity", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async (_op, { query }) => ({
    status: 200, headers: {}, data: query.activity
      ? { items: [{ id: "cedar", outcome: "Ship Cedar", activity: "waiting_capacity" }] }
      : { next_cursor: "second", items: [
        { id: "atlas", outcome: "Ship Atlas", activity: "running" },
        { id: "cedar", outcome: "Ship Cedar", activity: "waiting_capacity" },
      ] },
  }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <WorkItemQueue goal="releases" revision={1} total={80} />
  </ClientTestContext></PreferencesProvider>);
  const counts = within(await screen.findByRole("group", { name: "Counts on this page" }));
  expect(counts.getByText("On this page")).toBeTruthy();
  fireEvent.click(counts.getByRole("button", { name: "Waiting for an execution slot (1)" }));
  await waitFor(() => expect(screen.queryByText("Ship Atlas")).toBeNull());
  expect(await screen.findByText("Ship Cedar")).toBeTruthy();
  expect(bridge.request.mock.calls.map(([op, opts]) => [op, opts?.query])).toContainEqual([
    "listHyperTasks", { objective_id: "releases", activity: "waiting_capacity", limit: 50 },
  ]);
});

it("loads the whole objective only when requested and returns to page counts without fetching other pages", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const reads: string[] = [];
  bridge.request.mockImplementation(async (op) => {
    reads.push(op);
    return { status: 200, headers: {}, data: op === "getHyperObjectiveProgress"
      ? { captured_at: "2026-11-22T09:00:00Z", activities: { waiting_capacity: 70, running: 10 } }
      : { next_cursor: "second", items: [{ id: "atlas", outcome: "Ship Atlas", activity: "running" }] } };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <WorkItemQueue goal="releases" revision={1} total={80} />
  </ClientTestContext></PreferencesProvider>);
  const all = await screen.findByRole("button", { name: "Count all work items" });
  expect(reads).toEqual(["listHyperTasks"]);
  fireEvent.click(all);
  const counts = within(await screen.findByRole("group", { name: "All work item counts" }));
  expect(await counts.findByRole("button", { name: "Waiting for an execution slot (70)" })).toBeTruthy();
  expect(bridge.request.mock.calls).toContainEqual(["getHyperObjectiveProgress", { path: { objective_id: "releases" } }]);
  fireEvent.click(screen.getByRole("button", { name: "Show page counts" }));
  expect(screen.getByRole("group", { name: "Counts on this page" })).toBeTruthy();
  expect(reads).toEqual(["listHyperTasks", "getHyperObjectiveProgress"]);
});

it("updates an open work item when an unrelated ordinary run takes the last slot", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  const goal = { id: "release", title: "Check releases", intent: "active", input_revision: 1, work_item_count: 1 };
  let occupied = false;
  bridge.request.mockImplementation(async (op) => {
    const item = { id: "ledger", outcome: "Review the ledger", activity: occupied ? "waiting_capacity" : "ready" };
    let data: unknown = { items: [] };
    if (op === "getHyperAgent") data = { database_epoch: "test", dispatch_enabled: true, capacity: {
      service_limit: 1, managed_limit: 1, foreground_active: Number(occupied), managed_executing: 0,
      managed_reserved: 0, available: Number(!occupied),
    } };
    if (op === "listHyperObjectives") data = { items: [goal] };
    if (op === "getHyperObjective") data = goal;
    if (op === "listHyperTasks") data = { items: [item] };
    if (op === "getHyperTask") data = item;
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={context}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: "Check releases" }));
  fireEvent.click(await screen.findByRole("button", { name: /Review the ledger.*Ready for dispatch/ }));
  await screen.findByText("Source revision");
  bridge.request.mockClear();
  occupied = true;
  const updates = new EventRefresh(context.api);
  try {
    updates.accept({ type: "run.status", run_id: "ordinary", session_id: "other", payload: { status: "running" },
      sequence: 1, event_id: "outside", timestamp: "" });
    await screen.findByRole("button", { name: /Review the ledger.*Waiting for an execution slot/ });
    expect(bridge.request.mock.calls.filter(([op]) => op === "getHyperTask")).toHaveLength(1);
  } finally {
    updates.dispose();
  }
});

it("shows service-wide startup progress, then distinguishes work requiring manual review", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  let phase = "checking";
  const api = clientContext();
  bridge.request.mockImplementation(async (op) => ({
    status: 200,
    headers: {},
    data:
      op === "getHyperAgent"
        ? {
            database_epoch: "epoch",
            startup_recovery: {
              phase,
              total: 1000,
              remaining: phase === "checking" ? 15 : 0,
              needs_review: phase === "checking" ? 0 : 2,
            },
          }
        : { items: [] },
  }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={api}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const progress = await screen.findByRole("progressbar", {
    name: "Startup checks",
  });
  expect(progress.getAttribute("aria-valuenow")).toBe("985");
  expect(progress.getAttribute("aria-valuemax")).toBe("1000");
  phase = "completed";
  await waitFor(() => expect(screen.queryByRole("progressbar")).toBeNull(), {
    timeout: 4000,
  });
  expect(await screen.findByText("2 flagged for manual review at startup")).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "Workspace directory" }),
  ).toBeTruthy();
});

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
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../src/features/hyperagent/HyperAgentPage";
import { WorkspaceTargets } from "../src/features/hyperagent/WorkspaceTargets";
import { InquiryResponse } from "../src/features/hyperagent/WorkspaceReports";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { ClientContext } from "../src/state/client-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), downloadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
  vi.resetAllMocks();
});

function setup(overrides: Partial<ClientContext> = {}) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ workspaceId: "an-unrelated-workspace", ...overrides });
  const view = () => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>
  );
  render(view());
  return { context, view };
}
const reply = (data: unknown) => ({ status: 200, headers: {}, data });

it("focuses the exact original request even when another objective was last open", async () => {
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "db"]), "other");
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "db" });
    if (op === "getHyperObjective") return reply({ id: "stock", title: "Stock", input_revision: 8 });
    if (op === "listHyperObjectiveInputs") return reply({ items: [
      { id: "follow", issuer_kind: "user", input_revision: 2, text: "Count the original stock." },
      { id: "other-input", issuer_kind: "user", input_revision: 8, text: "Later unrelated request." },
    ] });
    return reply({ items: [] });
  });
  setup({ objectiveSource: { databaseEpoch: "db", objectiveId: "stock", inputId: "follow", revision: 2 } });
  const source = (await screen.findByText("Count the original stock.")).closest("[data-message-id]")!;
  await waitFor(() => expect(document.activeElement).toBe(source));
  expect(screen.queryByText("Later unrelated request.")).toBeNull();
  expect(bridge.request.mock.calls.filter(([op]) => op === "listHyperObjectiveInputs").every(
    ([, options]) => options.path.objective_id === "stock" && options.query.input_revision === 2,
  )).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Show full conversation" }));
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message HyperAgent" })));
});

it("keeps a link from a restored database away from a different objective", async () => {
  bridge.request.mockImplementation(async op => reply(op === "getHyperAgent" ? { database_epoch: "restored" } : {}));
  setup({ objectiveSource: { databaseEpoch: "original", objectiveId: "stock", inputId: "follow", revision: 2 } });
  expect(await screen.findByText("This request belongs to a different database version.")).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => op === "getHyperObjective" || op === "listHyperObjectiveInputs"))
    .toBe(false);
});

it("requires an explicit workspace write choice and clears the grant from the next objective", async () => {
  const bodies: Record<string, unknown>[] = [];
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "write-choice" });
    if (op === "createHyperObjective") {
      bodies.push(options.body);
      return reply({ objective_id: "saved", input_id: "source", input_revision: 1 });
    }
    return reply({ items: [] });
  });
  setup();
  const permissions = await screen.findByRole("button", { name: "Workspace task permissions" });
  expect(permissions.textContent).toContain("Workspace read-only");
  fireEvent.click(permissions);
  const writeChoice = await screen.findByRole("option", { name: "Workspace access" });
  expect(writeChoice.textContent).toContain("Edit files and run commands in the workspace");
  fireEvent.click(writeChoice);
  const editor = screen.getByRole("textbox", { name: "Message HyperAgent" });
  fireEvent.change(editor, { target: { value: "Fix Harbor stock." } });
  fireEvent.keyDown(editor, { key: "Enter" });
  await waitFor(() => expect(bodies).toEqual([{
    database_epoch: "write-choice", text: "Fix Harbor stock.", execution_settings: { permission_level: "workspace_full" },
  }]));
  fireEvent.click(screen.getByRole("button", { name: "New objective" }));
  expect((await screen.findByRole("button", { name: "Workspace task permissions" })).textContent)
    .toContain("Workspace read-only");
});

it("saves Goal with the new objective draft and retries the unchanged instruction once", async () => {
  const prompt = "Verify the Harbor release.";
  const submissions: { body: unknown; headers: Record<string, string> }[] = [];
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "goal-choice" });
    if (op === "createHyperObjective") {
      submissions.push(options);
      if (submissions.length === 1) throw Error("Response lost");
      return reply({ objective_id: "selected", input_id: "original", input_revision: 1 });
    }
    return reply({ items: [] });
  });
  const { view } = setup();
  const editor = await screen.findByRole("textbox", { name: "Message HyperAgent" });
  fireEvent.change(editor, { target: { value: "/goal" } });
  fireEvent.keyDown(editor, { key: "Enter" });
  await screen.findByRole("button", { name: "Turn off Goal" });
  expect(submissions).toEqual([]);
  cleanup();
  render(view());
  fireEvent.click(await screen.findByRole("button", { name: "Turn off Goal" }));
  fireEvent.click(screen.getByRole("button", { name: "Use Goal for new workspace tasks" }));
  const restored = screen.getByRole("textbox", { name: "Message HyperAgent" });
  fireEvent.change(restored, { target: { value: prompt } });
  fireEvent.keyDown(restored, { key: "Enter" });
  await screen.findByText("Response lost");
  fireEvent.click(screen.getByRole("button", { name: "Retry submission" }));
  await waitFor(() => expect(submissions).toHaveLength(2));
  expect(submissions[0].body).toEqual({
    database_epoch: "goal-choice", text: prompt, execution_settings: { verification_strategy: "goal" },
  });
  expect(submissions[1]).toEqual(submissions[0]);
});

it("opens objective history from the current title and returns focus after Escape", async () => {
  const goal = { id: "ledger", title: "Review the on-call handoff", intent: "active" };
  bridge.request.mockImplementation(async op => {
    if (op === "getHyperAgent") return reply({ database_epoch: "database" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply(goal);
    return reply({ items: [] });
  });
  setup();
  const picker = await screen.findByRole("button", { name: "Objective history" });
  fireEvent.click(picker);
  fireEvent.click(await screen.findByRole("button", { name: goal.title }));
  await waitFor(() => expect(picker.textContent).toContain(goal.title));
  fireEvent.click(picker);
  const current = await screen.findByRole("button", { name: goal.title });
  expect(current.getAttribute("aria-current")).toBe("true");
  current.focus();
  fireEvent.keyDown(current, { key: "Escape" });
  expect(picker.getAttribute("aria-expanded")).toBe("false");
  expect(document.activeElement).toBe(picker);
  fireEvent.click(screen.getByRole("button", { name: "Workspace directory" }));
  expect(picker.textContent).toContain(goal.title);
});

it("copies only the original request and attributes the plan to its recorded model and time", async () => {
  const goal = { id: "ledger", title: "Quarterly ledger", intent: "active", version: 3, input_revision: 1 };
  const instruction = "Check the first total.\nKeep the second total unchanged.";
  const submitted = "2026-11-17T07:15:00Z", answered = "2026-11-17T07:17:00Z";
  const row = {
    id: "source", issuer_kind: "user", text: instruction, created_at: submitted, input_revision: 1,
    planning: { status: "proposed", summary: "Inspect both totals", job_id: "first-job",
      model_ref: "local/reviewer", provider_name: "Local", responded_at: answered },
  };
  bridge.request.mockImplementation(async op => {
    if (op === "getHyperAgent") return reply({ database_epoch: "database" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply(goal);
    if (op === "listHyperObjectiveInputs") return reply({ items: [row] });
    return reply({ items: [] });
  });
  const copied = vi.fn().mockResolvedValue(undefined);
  const original = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: copied } });
  try {
    setup();
    fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
    fireEvent.click(await screen.findByRole("button", { name: goal.title }));
    const user = await screen.findByRole("group", { name: "You" });
    expect(user.querySelector("time")?.dateTime).toBe(submitted);
    fireEvent.click(within(user).getByRole("button", { name: "Copy message" }));
    await waitFor(() => expect(copied).toHaveBeenCalledWith(instruction));
    const agent = within(screen.getByRole("log")).getByRole("group", { name: "HyperAgent" });
    expect(within(agent).getByText("Inspect both totals")).toBeTruthy();
    const signature = within(agent.querySelector("footer")!);
    expect(signature.getByRole("time").getAttribute("datetime")).toBe(answered);
    expect(signature.getByText("reviewer")).toBeTruthy();
    expect(signature.queryByLabelText("Recorded model")).toBeNull();
  } finally {
    if (original) Object.defineProperty(navigator, "clipboard", original);
    else Reflect.deleteProperty(navigator, "clipboard");
  }
});

it("returns from an earlier history page directly to the latest requests in the same objective", async () => {
  const goal = { id: "ledger", title: "Monthly statements", intent: "paused", input_revision: 4 };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "database" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply(goal);
    if (op === "listHyperObjectiveInputs") {
      expect(options.path).toEqual({ objective_id: goal.id });
      return options.query?.cursor === "previous"
        ? reply({ items: [{ id: "old", text: "Original instruction", input_revision: 1 }] })
        : reply({
            items: [{ id: "latest", text: "Most recent instruction", input_revision: 4 }],
            next_cursor: "previous",
          });
    }
    return reply({ items: [] });
  });
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: goal.title }));
  fireEvent.click(await screen.findByRole("button", { name: "Older messages" }));
  await screen.findByText("Original instruction");
  fireEvent.click(screen.getByRole("button", { name: "Jump to latest" }));
  await screen.findByText("Most recent instruction");
  expect(screen.queryByText("Original instruction")).toBeNull();
  expect(bridge.request.mock.calls.filter(([op]) => op === "submitHyperObjectiveInput")).toHaveLength(0);
});

it("shows loading feedback for a selected objective while its details are in flight", async () => {
  const goal = { id: "release", title: "Release readiness", intent: "active", version: 3 };
  let complete!: (response: ReturnType<typeof reply>) => void;
  const pending = new Promise<ReturnType<typeof reply>>(resolve => { complete = resolve; });
  bridge.request.mockImplementation(async op => {
    if (op === "getHyperAgent") return reply({ database_epoch: "database" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return pending;
    return reply({ items: [] });
  });
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: goal.title }));
  expect(screen.getByText("Loading objective…").closest('[role="status"]')).toBeTruthy();
  expect(screen.queryByText("Submit an objective to see its status.")).toBeNull();
  expect(screen.queryByRole("button", { name: "Stop objective" })).toBeNull();
  await act(async () => complete(reply(goal)));
  expect(await screen.findByRole("button", { name: "Stop objective" })).toBeTruthy();
  expect(screen.queryByText("Loading objective…")).toBeNull();
});

it("opens a summary first and loads only the selected original proposal on request", async () => {
  const goal = { id: "ledger", title: "Review releases", intent: "active", input_revision: 2, version: 2 };
  const proposals = Array.from({ length: 21 }, (_, index) => ({
    outcome: `Archived release ${index + 1}`, workspace_reference: "Harbor",
  }));
  const archived = { id: "old", input_revision: 1, text: "First pass", planning: {
    input_revision: 1, status: "proposed", summary: "Original release plan", job_id: "job-1",
  } };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "database" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply(goal);
    if (op === "listHyperObjectiveInputs" && options.query?.input_revision === 1) {
      return reply({ items: [{ ...archived, planning: { ...archived.planning,
        plan: { summary: archived.planning.summary, proposals } } }] });
    }
    if (op === "listHyperObjectiveInputs") return reply({ items: [archived] });
    return reply({ items: [] });
  });
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: goal.title }));
  await screen.findByText("First pass");
  const initial = bridge.request.mock.calls.filter(([op]) =>
    op === "getHyperObjective" || op === "listHyperObjectiveInputs");
  expect(initial.map(([, options]) => options.query?.plan_view)).toEqual(["summary", "summary"]);
  expect(screen.getByText("Original release plan")).toBeTruthy();
  const disclosure = screen.getByRole("button", { name: "Original proposal" });
  expect(disclosure.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(disclosure);
  expect(await screen.findByText("Archived release 1")).toBeTruthy();
  expect(screen.queryByText("Archived release 21")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(screen.getByText("Archived release 21")).toBeTruthy();
  expect(screen.queryByText("Archived release 1")).toBeNull();
  expect(bridge.request.mock.calls.filter(([op, options]) =>
    op === "listHyperObjectiveInputs" && options.query?.input_revision === 1)).toEqual([
    ["listHyperObjectiveInputs", { path: { objective_id: "ledger" },
      query: { input_revision: 1, limit: 1, plan_view: "full" } }],
  ]);
  fireEvent.click(disclosure);
  expect(screen.queryByText("Archived release 21")).toBeNull();
});

it("inspects the sources of the selected decision and clears only the confirmed context version", async () => {
  const goal = { id: "ledger", title: "Plan the monthly audit", intent: "paused", input_revision: 2,
    context_epoch: 3, version: 19 };
  const basis = { id: "receipt", decision_id: "original", kind: "planning", model_ref: "local/inspector",
    input_revision: 1, context_epoch: 3, source_count: 4, prepared_at: "2026-11-22T10:00:00Z" };
  let contextEpoch = 3;
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "database" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply({ ...goal, context_epoch: contextEpoch });
    if (op === "getHyperObjectiveContext") return reply({ objective_id: "ledger", database_epoch: "database",
      context_epoch: contextEpoch, items: contextEpoch === 3 ? [basis] : [] });
    if (op === "listHyperContextSources") return reply({ items: [{ kind: "user_input", resource_id: "original",
      input_id: "original", input_revision: 1, version: 1, digest: "digest", included: true, available: true },
      ...[["manifest", "semantic"], ["labels", "keyword"], ["legacy", undefined]].map(([id, method]) => ({
        kind: "memory", resource_id: id, version: 1, included: true, available: true, retrieval_method: method,
      }))] });
    if (op === "listHyperObjectiveInputs" && options.query?.input_revision === 1)
      return reply({ items: [{ id: "original", input_revision: 1, text: "Count the green invoices." }] });
    if (op === "clearHyperObjectiveContext") {
      contextEpoch++;
      return reply({ objective_id: "ledger", context_epoch: contextEpoch, restarted_decisions: 0 });
    }
    return reply({ items: [] });
  });
  const { context } = setup();
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: /Plan the monthly audit/ }));
  fireEvent.click(await screen.findByText("Technical details", { selector: ".hyper-objective-technical > summary" }));
  const inspect = await screen.findByRole("button", { name: "Coordination context" });
  expect(bridge.request.mock.calls.some(([op]) => op === "getHyperObjectiveContext")).toBe(false);
  fireEvent.click(inspect);
  fireEvent.click(await screen.findByRole("button", { name: /local\/inspector/ }));
  expect(bridge.request).toHaveBeenCalledWith("listHyperContextSources", expect.objectContaining({
    path: { objective_id: "ledger", receipt_id: "receipt" },
  }));
  expect(await screen.findByRole("button", { name: /Coordination memory.*Semantic match/ })).toBeTruthy();
  expect(screen.getByRole("button", { name: /Coordination memory.*Keyword match/ })).toBeTruthy();
  expect(screen.getByRole("button", { name: /^Coordination memory.*Revision 1$/ })).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => op === "getHyperMemory")).toBe(false);
  fireEvent.click(await screen.findByRole("button", { name: /Original instruction/ }));
  expect(await screen.findByText("Count the green invoices.")).toBeTruthy();
  const inputKey = context.api.key("listHyperObjectiveInputs", {
    path: { objective_id: "ledger" }, query: { input_revision: 1, plan_view: "summary" },
  });
  expect(context.api.snapshot(inputKey).data).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: /Original instruction/ }));
  await waitFor(() => expect(context.api.snapshot(inputKey).data).toBeUndefined());
  fireEvent.click(screen.getByRole("button", { name: "Clear coordination context" }));
  expect(bridge.request.mock.calls.some(([op]) => op === "clearHyperObjectiveContext")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Confirm clear" }));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("clearHyperObjectiveContext", expect.objectContaining({
    path: { objective_id: "ledger" }, body: { database_epoch: "database" },
    headers: expect.objectContaining({ "If-Match": '"3"' }),
  })));
  expect(await screen.findByText("No recorded decisions in this context.")).toBeTruthy();
});

it("keeps an applied acceptance decision visible after its report changes and opens the actual owner", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext({ workspaceId: "catalog" });
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperTask") {
      expect(options).toMatchObject({ path: { task_id: "verify-page" }, query: { objective_id: "orders" } });
      return reply({ id: "verify-page", objective_id: "orders", workspace_id: "page", session_id: "page-session" });
    }
    return reply({ items: [] });
  });
  render(<PreferencesProvider><ClientTestContext value={context}>
    <InquiryResponse goal="orders" inquiry={{ kind: "review", status: "superseded", reason: "report_sources_changed",
      assignments: [{ requirement_id: "original:12:34", text: "Reopen the saved order.", owner_task_id: "verify-page",
        owner_outcome: "Check the page", owner_workspace_name: "Storefront" }] }} />
  </ClientTestContext></PreferencesProvider>);
  expect(screen.getByText("Acceptance assigned")).toBeTruthy();
  expect(screen.getByText("Reopen the saved order.")).toBeTruthy();
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: /Storefront.*Check the page/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Open workspace conversation" }));
  expect(context.selectWorkspace).toHaveBeenCalledWith("page");
  expect(context.selectSession).toHaveBeenCalledWith("page-session");
});

it("identifies both sides of an acceptance transfer and opens the selected original work item", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  bridge.request.mockImplementation(async (op, options) => {
    if (op !== "getHyperTask") return reply({ items: [] });
    const id = options.path.task_id;
    return reply({ id, objective_id: "orders", workspace_id: id, session_id: id + "-chat" });
  });
  render(<PreferencesProvider><ClientTestContext value={context}>
    <InquiryResponse goal="orders" inquiry={{ kind: "review", status: "superseded", reason: "report_sources_changed",
      assignments: [{ requirement_id: "joint", text: "Reopen the order.", owner_task_id: "reader",
        owner_workspace_name: "Reader", owner_outcome: "Check the page",
        previous_owner: { task_id: "ledger", workspace_name: "Ledger", outcome: "Check the API" } }] }} />
  </ClientTestContext></PreferencesProvider>);
  expect(bridge.request).not.toHaveBeenCalled();
  expect(screen.getByRole("status").textContent).toContain("The responsibility change below was recorded");
  const previous = screen.getByRole("button", { name: /Ledger.*Previous owner/ });
  expect(screen.getByRole("button", { name: /Reader.*Receiving owner/ })).toBeTruthy();
  fireEvent.click(previous);
  fireEvent.click(await screen.findByRole("button", { name: "Open workspace conversation" }));
  expect(context.selectSession).toHaveBeenCalledWith("ledger-chat");
});

it("opens the receiving work item from a recorded dependency change after its reports change", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  const source = { id: "report-1", kind: "needs_decision", task_id: "archive", workspace_name: "Archive",
    run_id: "report-run", generation: 1, version: 2, digest: "original-digest" };
  bridge.request.mockImplementation(async (op, params) => {
    if (op === "getHyperTask") return reply({ id: params.path.task_id, session_id: "dashboard-chat", workspace_id: "dashboard" });
    if (op === "listHyperTaskReports" && params.query?.report_id === source.id)
      return reply({ items: [{ ...source, summary: "Ledger supplied the format." }] });
    return reply({ items: [] });
  });
  render(<PreferencesProvider><ClientTestContext value={context}>
    <InquiryResponse goal="orders" inquiry={{ kind: "review", status: "superseded", reason: "report_sources_changed",
      dependency_changes: [{ edge_id: "edge-format", required_result: "Ledger format", source_report_id: "report-1",
        source_report: source,
        previous_supplier: { task_id: "archive", workspace_name: "Archive", outcome: "Check inventory" },
        supplier: { task_id: "ledger", workspace_name: "Ledger", outcome: "Publish format" },
        recipient: { task_id: "page", workspace_name: "Dashboard", outcome: "Read format" } }] }} />
  </ClientTestContext></PreferencesProvider>);
  expect(screen.getByText("Ledger format")).toBeTruthy();
  expect(screen.getByRole("button", {name: /Archive.*Previous supplier/})).toBeTruthy();
  expect(screen.getByRole("button", {name: /Ledger.*File supplier/})).toBeTruthy();
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", {name: /Dashboard.*File recipient/}));
  fireEvent.click(await screen.findByRole("button", {name: "Open workspace conversation"}));
  expect(context.selectWorkspace).toHaveBeenCalledWith("dashboard");
  expect(context.selectSession).toHaveBeenCalledWith("dashboard-chat");
  fireEvent.click(screen.getByRole("button", { name: /Source report.*Archive/ }));
  expect(await screen.findByText("Ledger supplied the format.")).toBeTruthy();
});

it("opens the native task picker on demand and adopts only the confirmed execution", async () => {
  const choice = {
    id: "choice", version: 4, input_revision: 1, source_input_id: "source", outcome: "Verify totals",
    state: "needs_reference", candidates: [],
  };
  const candidates = ["east", "west"].map((side) => ({
    workspace_id: side, workspace_name: side, session_id: "session-" + side, session_title: side + " ledger",
    development_id: "development-" + side, goal: "Recount invoices", run_id: "run-" + side,
    source_version: "revision-" + side, run_status: side === "west" ? "waiting_approval" : "succeeded",
  }));
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "epoch" });
    if (op === "listHyperObjectives") return reply({ items: [{ id: "o", title: "Check adopted totals" }] });
    if (op === "getHyperObjective") return reply({
      id: "o", intent: "active", input_revision: 1, version: 2, planning: { status: "proposed" },
    });
    if (op === "listHyperObjectiveInputs") return reply({ items: [{ id: "source", input_revision: 1, text: "Check totals" }] });
    if (op === "listHyperTargetResolutions") return reply({ items: [choice] });
    if (op === "listHyperAdoptionCandidates") return reply({ items: candidates });
    if (op === "adoptHyperTask") return reply({ ...choice, objective_id: "o", adoption_run_id: "run-west" });
    return reply({ items: [] });
  });
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", {name: /Check adopted totals/}));
  const actions = within(await screen.findByRole("group", { name: "Workspace actions" }));
  expect(actions.getByRole("button", { name: "Look up workspace" })).toBeTruthy();
  const choose = actions.getByRole("button", { name: "Continue an existing task" });
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperAdoptionCandidates")).toBe(false);
  fireEvent.click(choose);
  const west = await screen.findByRole("radio", {name: /west ledger/});
  expect(west.closest("label")?.textContent).toContain("Waiting for approval");
  expect(screen.getByRole("radio", {name: /east ledger/}).closest("label")?.textContent).toContain("Completed");
  expect(bridge.request).toHaveBeenCalledWith("listHyperAdoptionCandidates",
    expect.objectContaining({query: {resolution_id: "choice", limit: 50}}));
  fireEvent.click(west);
  expect(bridge.request.mock.calls.some(([op]) => op === "adoptHyperTask")).toBe(false);
  fireEvent.click(screen.getByRole("button", {name: "Use selected task"}));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("adoptHyperTask", expect.objectContaining({
    path: {objective_id: "o"},
    headers: expect.objectContaining({"If-Match": '"4"'}),
    body: {database_epoch: "epoch", resolution_id: "choice", run_id: "run-west", source_version: "revision-west"},
  })));
});

it("shows captured progress and opens only the cited original workspace report", async () => {
  const goal = {id:"review",title:"Check versions",intent:"active",input_revision:1};
  const source = {id:"report-1", kind:"result", workspace_id:"catalog",workspace_name:"Catalog", task_id:"work",
    run_id:"run", generation:2, session_id:"chat",version:1,digest:"v1"};
  const snapshot = {captured_at:"2026-11-21T00:00:00Z",plan_revision:1,closure:"open",activities:{running:2}};
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return reply({database_epoch:"local"});
    if (op === "listHyperObjectives") return reply({items:[goal]});
    if (op === "getHyperObjective") return reply(goal);
    if (op === "listHyperObjectiveInputs") return reply({items:[
      {id:"analysis",input_revision:3,text:"What do the workspace reports say?",delivery_state:"report_review",
        inquiry:{kind:"review",status:"answered",model_ref:"vendor/model",snapshot,sources:[source],
          analysis:{summary:"Versions differ.",next_steps:["Align the exporter."],source_numbers:[1]}}},
      {id:"status",input_revision:2,text:"How is it going?",delivery_state:"status_report",
        inquiry:{kind:"status",status:"recorded",snapshot}},
    ]});
    if (op === "listHyperTaskReports") {
      expect(options.path.task_id).toBe("work");
      expect(options.query).toMatchObject({report_id:"report-1",objective_id:"review"});
      return reply({items:[{...source,summary:"The catalogue uses version seven."}]});
    }
    return reply({items:[]});
  });
  setup();
  fireEvent.click(await screen.findByRole("button", {name:"Objective history"}));
  fireEvent.click(await screen.findByText("Check versions"));
  expect((await screen.findByText("How is it going?")).closest("article")?.textContent).toMatch(/Running\s*2/);
  expect(await screen.findByText("Versions differ.")).toBeTruthy();
  expect(screen.getByText("Align the exporter.")).toBeTruthy();
  expect(bridge.request.mock.calls.filter(([op]) => op === "listHyperTaskReports")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", {name:/Catalog/}));
  expect(await screen.findByText("The catalogue uses version seven.")).toBeTruthy();
});

it("shows the real recipient and delivery state of a follow-up and opens its workspace session", async () => {
  const goal = { id: "addressed", title: "Review both ledgers", input_revision: 2, intent: "active" };
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "followup" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply(goal);
    if (op === "listHyperObjectiveInputs") return reply({ items: [{
      id: "second", text: "Check the balance in billing.", input_revision: 2, delivery_state: "addressed",
      deliveries: [
        { work_item_id: "a", workspace_id: "billing", workspace_name: "Billing", outcome: "Review accounts",
          session_id: "billing-session", state: "delivered" },
        { work_item_id: "b", workspace_id: "audit", workspace_name: "Audit", outcome: "Review evidence",
          session_id: "audit-session", state: "held", reason: "work_item_pause" },
        { work_item_id: "c", workspace_id: "shipping", workspace_name: "Shipping", outcome: "Check manifest",
          session_id: null, state: "pending", reason: "awaiting_assignment" },
        { work_item_id: "d", workspace_id: "accounts", workspace_name: "Accounts", outcome: "Check report",
          session_id: "accounts-session", state: "held", reason: "execution_reference_unavailable" },
      ],
    }] });
    return reply({ items: [] });
  });
  const { context } = setup();
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: goal.title }));
  const billing = await screen.findByRole("button", { name: /Billing.*Review accounts/ });
  expect(billing.closest("li")?.textContent).toContain("Workspace received");
  expect(screen.getByText("Audit").closest("li")?.textContent).toContain("On hold");
  expect(screen.getByText("Shipping").closest("li")?.textContent).toContain("Waiting for the first assignment");
  expect(screen.getByText("Accounts").closest("li")?.textContent)
    .toContain("The referenced result or execution changed");
  fireEvent.click(billing);
  expect(context.selectWorkspace).toHaveBeenCalledWith("billing");
  expect(context.selectSession).toHaveBeenCalledWith("billing-session");
});

it("places a cited result in the objective composer and sends only after the user submits", async () => {
  const goal = { id: "ledger", title: "Verify the ledger", intent: "active", input_revision: 1 };
  const source = {
    id: "hreport_" + "a".repeat(32), kind: "result", workspace_id: "west", workspace_name: "Ledger", task_id: "task",
    session_id: "session", run_id: "run", version: 1, generation: 1, digest: "digest",
  };
  let submitted = false;
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "local" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply(goal);
    if (op === "listHyperObjectiveInputs") return reply({ items: [...(submitted ? [{
      id: "follow", input_revision: 2, text: "Check the posted total.", delivery_state: "addressed",
      deliveries: [{ work_item_id: "task", session_id: "session", outcome: "Check totals",
        workspace_id: "west", workspace_name: "Ledger", state: "delivered", continue_from: source }],
    }] : []), {
      id: "question", text: "Review the reports", input_revision: 1, delivery_state: "report_review",
      inquiry: { kind: "review", status: "answered", sources: [source],
        analysis: { summary: "Check the July totals.", source_numbers: [1] } },
    }] });
    if (op === "listHyperTaskReports") return reply({ items: [{ ...source, summary: "July is provisional." }] });
    if (op === "submitHyperObjectiveInput") {
      submitted = true;
      return reply({ objective_id: goal.id, input_id: "follow" });
    }
    return reply({ items: [] });
  });
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: goal.title }));
  fireEvent.click(await screen.findByRole("button", { name: /\[1\] Ledger/ }));
  fireEvent.click(await screen.findByRole("button", { name: "Continue from this result" }));
  const composer = screen.getByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
  expect(composer.value).toBe("");
  expect(screen.getByText("Continuing from a result").parentElement?.textContent).toContain("Ledger");
  expect(bridge.request.mock.calls.some(([op]) => op === "submitHyperObjectiveInput")).toBe(false);
  const instruction = "Check the posted total.";
  fireEvent.change(composer, { target: { value: instruction } });
  fireEvent.submit(composer.closest("form")!);
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("submitHyperObjectiveInput",
    expect.objectContaining({
      path: { objective_id: goal.id }, body: { database_epoch: "local", text: instruction, continue_from: source },
    }),
  ));
  fireEvent.click(await screen.findByRole("button", { name: "Open referenced result" }));
  expect(screen.getByText("Check the posted total.").closest("article")?.textContent).toContain("July is provisional.");
});

it("shows both joint attempts and the HTTP result for each tested page version", async () => {
  const goal = { id: "paired", title: "Save through the service", input_revision: 1, intent: "active" };
  const outcome = "Reopen the record from the page.";
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "joint-history" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply(goal);
    if (op === "listHyperRequirements") return reply({ items: [{
      id: "source:0:31", state: "joint_verified", text: outcome, owner_task_id: "web",
      participants: [{ task_id: "web", workspace_name: "Ledger Web" }],
    }] });
    if (op === "getHyperTask") return reply({ id: "web", dependency_count: 1 });
    if (op === "listHyperJointAttempts") return reply({ items: ["passed", "failed", "passed"].map((status, index) => ({
      process_id: "p" + index, report_artifact_id: "report" + index,
      snapshot_digest: "sha256:" + (index ? "b" : "a").repeat(64),
      source: { path: "ledger.py", publication_version: 1,
        upstream: index === 0 ? [{ path: "edition.txt", publication_version: 2, handoff_id: "edition-two" }] : [] },
      check: { status, requirement: outcome, value_confirmed: status === "passed", resource_confirmed: index === 0,
        write: { method: "POST", status: 201 }, read: { method: "GET", status: index === 1 ? 404 : 200 } },
    })) });
    return reply({ items: [] });
  });
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByText(goal.title));
  expect((await screen.findByRole("button", { name: "Delivery checklist" })).getAttribute("aria-expanded")).toBe("true");
  expect(await screen.findByText("Joint verification passed")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /Ledger Web/ }));
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperJointAttempts")).toBe(false);
  fireEvent.click(await screen.findByRole("button", { name: "Joint verification history" }));
  expect(await screen.findByText("GET 404")).toBeTruthy();
  expect(screen.getAllByText("GET 200")).toHaveLength(2);
  const versions = screen.getByText(/Upstream versions used/).closest("details")!;
  expect(versions.open).toBe(false);
  fireEvent.click(versions.querySelector("summary")!);
  expect(versions.open).toBe(true);
  expect(versions.textContent).toContain("edition.txt");
  expect(versions.textContent).toContain("v2");
  const earlier = screen.getByText("Earlier verification").closest("li");
  expect(earlier?.textContent).toContain("The read could not be matched to the saved record.");
  expect(screen.getAllByRole("button", { name: "View acceptance report" })).toHaveLength(3);
  for (const raw of document.querySelectorAll(".hyper-joint-attempts .hyper-report-originals > summary"))
    fireEvent.click(raw);
  expect(screen.getAllByRole("button", { name: "Download original JSON" })).toHaveLength(3);
});

it("opens the original delivery checklist and distinguishes an unassigned result from missing joint evidence", async () => {
  const goal = { id: "ledger", title: "Review the ledger", input_revision: 1, intent: "active", unassigned_required: 1 };
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "checklist" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply(goal);
    if (op === "listHyperRequirements") return reply({ items: [
      { id: "s1", text: "Publish the format.", state: "unassigned", participants: [] },
      { id: "s2", text: "Save and reopen the record.", state: "joint_evidence_required",
        owner_task_id: "web", participants: [
          { task_id: "api", workspace_name: "Ledger API", outcome: "API" },
          { task_id: "web", workspace_name: "Ledger Web", outcome: "Page" },
        ] },
    ] });
    return reply({ items: [] });
  });
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: "Review the ledger" }));
  const toggle = await screen.findByRole("button", { name: "Delivery checklist" });
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  expect(bridge.request.mock.calls.filter(([op]) => op === "listHyperRequirements")).toHaveLength(1);
  expect((await screen.findByText("Publish the format.")).closest("li")?.textContent).toContain("No acceptance owner");
  const joint = screen.getByText("Save and reopen the record.").closest("li")?.textContent;
  expect(joint).toContain("Joint verification needed");
  expect(joint).toContain("Ledger API");
  expect(joint).toContain("Ledger Web");
});

it("submits only the designated file and both chosen workspace identities", async () => {
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "file-intake" });
    if (op === "listHyperWorkspaces")
      return options.query.query === "Ledger App"
        ? reply({
            items: [{ id: "app", name: "Ledger App", root_path: "C:/app" }],
          })
        : reply({
            items: [{ id: "api", name: "Ledger API", root_path: "C:/api" }],
            next_cursor: "another-page",
          });
    if (op === "createHyperObjective")
      return reply({ objective_id: "accepted", input_id: "input" });
    return reply({ items: [] });
  });
  setup();
  const add = await screen.findByRole("button", {
    name: "Designate a file to deliver",
  });
  expect(
    bridge.request.mock.calls.filter(([op]) => op === "listHyperWorkspaces"),
  ).toHaveLength(0);
  fireEvent.click(add);
  fireEvent.change(
    screen.getByRole("textbox", { name: "Message HyperAgent" }),
    { target: { value: "Deliver the ledger." } },
  );
  expect(
    (screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Source workspace" }));
  fireEvent.click(await screen.findByRole("option", { name: /Ledger API/ }));
  fireEvent.click(screen.getByRole("button", { name: "Receiving workspace" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Search workspaces" }), {
    target: { value: "Ledger App" },
  });
  fireEvent.click(await screen.findByRole("option", { name: /Ledger App/ }));
  expect(
    bridge.request.mock.calls.some(
      ([op, options]) => op === "listHyperWorkspaces" && options.query.cursor,
    ),
  ).toBe(false);
  fireEvent.change(
    screen.getByRole("textbox", { name: "Relative file path" }),
    { target: { value: "formats/ledger.txt" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("createHyperObjective", {
      query: { new_conversation: true },
      headers: { "Idempotency-Key": expect.any(String) },
      body: {
        database_epoch: "file-intake",
        text: "Deliver the ledger.",
        file_handoffs: [
          {
            producer_workspace_id: "api",
            recipient_workspace_id: "app",
            path: "formats/ledger.txt",
          },
        ],
      },
    }),
  );
});

it("opens the versioned reply and exact checkpoint from the workspace's execution report", async () => {
  const item = {
    id: "assigned",
    objective_id: "goal",
    outcome: "Review the totals",
    workspace_name: "Ledger",
    state: "dispatched",
    activity: "execution_finished",
    dependency_count: 0,
    input_revision: 1,
  };
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "reports" });
    if (op === "listHyperObjectives")
      return reply({ items: [{ id: "goal", title: "Close the ledger" }] });
    if (op === "getHyperObjective")
      return reply({
        id: "goal",
        intent: "active",
        work_item_count: 1,
        input_revision: 1,
      });
    if (op === "listHyperTasks") return reply({ items: [item] });
    if (op === "getHyperTask")
      return reply({
        ...item,
        workspace_id: "ledger-ws",
        session_id: "original-session",
        run_id: "source-run",
        execution: {
          generation: 1,
          run_status: "succeeded",
          checkpoint_id: "point",
          checks: [
            { name: "ledger-totals", required: true, status: "blocked" },
          ],
          delivery: {
            message_id: "answer",
            message_version: 3,
            message_digest: "digest",
            verification_status: "incomplete",
          },
        },
      });
    return reply({ items: [] });
  });
  const { context } = setup();
  fireEvent.click(
    await screen.findByRole("button", { name: "Objective history" }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Close the ledger" }),
  );
  fireEvent.click(
    await screen.findByRole("button", {
      name: /Review the totals.*Execution finished/,
    }),
  );
  await screen.findByText("ledger-totals");
  expect(screen.getByText("Verification incomplete")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Open final reply" }));
  expect(context.selectWorkspace).toHaveBeenCalledWith("ledger-ws");
  expect(context.selectSession).toHaveBeenCalledWith("original-session", {
    kind: "message",
    id: "answer",
    runId: "source-run",
    generation: 1,
    version: 3,
    digest: "digest",
  });
  fireEvent.click(screen.getByRole("button", { name: "Open checkpoint" }));
  expect(context.selectSession).toHaveBeenCalledWith("original-session", {
    kind: "checkpoint",
    id: "point",
    runId: "source-run",
    generation: 1,
  });
});

it("saves the global dispatch window without replacing the coordinator model", async () => {
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "getHyperAgent")
      return reply({
        database_epoch: "dispatch-epoch",
        config_revision: 4,
        dispatch_enabled: false,
        max_active_work_items: 5,
        coordinator_model_ref: "service/model",
      });
    return reply({ items: [] });
  });
  setup();
  fireEvent.click(
    await screen.findByRole("button", { name: "Dispatch settings" }),
  );
  fireEvent.click(
    screen.getByRole("switch", { name: "Automatically start workspace tasks" }),
  );
  const limit = screen.getByRole("textbox", {
    name: "Maximum active work items",
  });
  fireEvent.change(limit, { target: { value: "0" } });
  expect(
    (screen.getByRole("button", { name: "Save" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  fireEvent.change(limit, { target: { value: "3" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("updateHyperAgent", {
      body: {
        database_epoch: "dispatch-epoch",
        dispatch_enabled: true,
        max_active_work_items: 3,
      },
      headers: { "If-Match": '"4"', "Idempotency-Key": expect.any(String) },
    }),
  );
  await waitFor(() =>
    expect(
      screen.queryByRole("dialog", { name: "Dispatch settings" }),
    ).toBeNull(),
  );
});

it("keeps the narrow conversation usable and returns keyboard focus when status closes", async () => {
  bridge.request.mockImplementation(async (operation) =>
    reply(
      operation === "getHyperAgent"
        ? { database_epoch: "layout" }
        : { items: [] },
    ),
  );
  const measure = vi
    .spyOn(HTMLElement.prototype, "getBoundingClientRect")
    .mockReturnValue({ width: 520, height: 650 } as DOMRect);
  try {
    setup();
    const editor = await screen.findByRole("textbox", {
      name: "Message HyperAgent",
    });
    fireEvent.change(editor, { target: { value: "Keep this draft" } });
    const open = await screen.findByRole("button", {
      name: "Open objective status",
    });
    expect(screen.queryByRole("complementary")).toBeNull();
    open.focus();
    fireEvent.click(open);
    await screen.findByRole("dialog", { name: "Objective status" });
    expect(document.activeElement).toBe(
      screen.getByRole("button", { name: "Close objective status" }),
    );
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(open);
    expect((editor as HTMLTextAreaElement).value).toBe("Keep this draft");
  } finally {
    measure.mockRestore();
  }
});

it("opens a waiting work item and reads its actual prerequisite only on expansion", async () => {
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "dag-epoch" });
    if (op === "listHyperObjectives")
      return reply({ items: [{ id: "goal", title: "Release forecast" }] });
    if (op === "getHyperObjective")
      return reply({
        id: "goal",
        title: "Release forecast",
        input_revision: 2,
        version: 5,
        work_item_count: 2,
        unassigned_required: 1,
        intent: "active",
      });
    if (op === "listHyperTasks")
      return reply({
        items: [
          {
            id: "a",
            outcome: "Publish schema",
            workspace_name: "API",
            state: "ready",
            dependency_count: 0,
          },
          {
            id: "b",
            outcome: "Integrate forecast",
            workspace_name: "Console",
            state: "waiting_dependency",
            dependency_count: 1,
          },
        ],
      });
    if (op === "getHyperTask")
      return reply({
        id: "b",
        objective_id: "goal",
        input_revision: 2,
        session_id: null,
        requested_settings: {},
      });
    if (op === "listHyperTaskDependencies")
      return reply({
        items: [
          {
            id: "e",
            upstream_outcome: "Publish schema",
            required_result: "Versioned forecast contract",
            state: "awaiting_workspace",
          },
        ],
      });
    return reply({});
  });
  setup();
  fireEvent.click(
    await screen.findByRole("button", { name: "Objective history" }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Release forecast" }),
  );
  const task = await screen.findByRole("button", {
    name: /Integrate forecast/,
  });
  expect(task.getAttribute("aria-expanded")).toBe("false");
  expect(
    bridge.request.mock.calls.some(
      ([op]) => op === "getHyperTask" || op === "listHyperTaskDependencies",
    ),
  ).toBe(false);
  fireEvent.click(task);
  await screen.findByText("Versioned forecast contract");
  expect(screen.getByText("Upstream workspace not chosen")).toBeTruthy();
  expect(bridge.request).toHaveBeenCalledWith("listHyperTaskDependencies", {
    path: { task_id: "b" },
    query: { objective_id: "goal", limit: 50 },
  });
  fireEvent.click(task);
  expect(screen.queryByText("Versioned forecast contract")).toBeNull();
});

it("translates the workspace question and receipt while preserving the supplied outcome and path", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  render(
    <PreferencesProvider>
      <WorkspaceTargets
        enabled
        choose={() => {}}
        rows={[
          {
            id: "question",
            outcome: "Review ledger",
            state: "needs_choice",
            candidates: [{ id: "w", name: "Ledger", root_path: "/lab/Ledger" }],
          },
          {
            id: "receipt",
            outcome: "Open",
            state: "registered",
            workspace: { root_path: "/main/Ledger" },
            answer_text: "2",
          },
        ]}
      />
    </PreferencesProvider>,
  );
  expect(
    screen.getByText(
      "\u8fd9\u9879\u5de5\u4f5c\u7531\u54ea\u4e2a\u5de5\u4f5c\u533a\u8d1f\u8d23\uff1f",
    ),
  ).toBeTruthy();
  expect(screen.getByText("\u5de5\u5355\u5df2\u767b\u8bb0")).toBeTruthy();
  expect(screen.getByText("Open")).toBeTruthy();
  expect(screen.getByText("/main/Ledger")).toBeTruthy();
});

it.each([false, true])("confirms the only workspace without sending the draft (retry: %s)", async (retry) => {
  const workspace = { id: "workspace_release_docs", name: "Release Docs", root_path: "/release/docs" };
  const choice = {
    id: "choice", version: 4, source_input_id: "source", input_revision: 1,
    outcome: "Read release notes", state: "needs_choice", candidates: [workspace],
  };
  const accepted = { ...choice, objective_id: "release", state: "registered", workspace, work_item_id: "work" };
  let attempts = 0;
  let registered = false;
  bridge.request.mockImplementation(async op => {
    if (op === "getHyperAgent") return reply({ database_epoch: "epoch" });
    if (op === "getHyperObjective") return reply({
      id: "release", title: "Release review", intent: "active", input_revision: 1, planning: { status: "proposed" },
    });
    if (op === "listHyperObjectiveInputs") return reply({ items: [
      { id: "source", text: "Read the release notes.", input_revision: 1, issuer_kind: "user" },
    ] });
    if (op === "listHyperTargetResolutions") return reply({ items: [registered ? accepted : choice] });
    if (op === "answerHyperTargetResolution") {
      attempts++;
      if (retry && attempts === 1) throw Error("Lost confirmation response");
      registered = true;
      return reply(accepted);
    }
    return reply({ items: [] });
  });
  setup({ objectiveSource: { databaseEpoch: "epoch", objectiveId: "release", inputId: "source", revision: 1 } });
  await screen.findByRole("button", { name: "Show full conversation" });
  fireEvent.click(screen.getByRole("button", { name: "Show full conversation" }));
  const confirm = await screen.findByRole("button", { name: "Confirm workspace" });
  const draft = screen.getByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
  fireEvent.change(draft, { target: { value: "Keep this as an unsent draft." } });
  fireEvent.click(confirm);
  if (retry) {
    await screen.findByText("Lost confirmation response");
    fireEvent.click(screen.getByRole("button", { name: "Confirm workspace" }));
  }
  await screen.findByText("Work item registered");
  expect(draft.value).toBe("Keep this as an unsent draft.");
  expect(bridge.request.mock.calls.some(([op]) => op === "submitHyperObjectiveInput")).toBe(false);
  const calls = bridge.request.mock.calls.filter(([op]) => op === "answerHyperTargetResolution");
  expect(calls).toHaveLength(retry ? 2 : 1);
  expect(calls[0][1]).toEqual({
    path: { objective_id: "release", resolution_id: "choice" },
    headers: { "If-Match": '"4"', "Idempotency-Key": expect.any(String) },
    body: { database_epoch: "epoch", text: workspace.id },
  });
  if (retry) expect(calls[1][1]).toEqual(calls[0][1]);
});

it.each(["normal", "lost response", "navigate and edit", "two questions", "natural reply", "natural two questions"])(
  "keeps a workspace answer tied to its displayed question (%s)",
  async (scenario) => {
    const answer = scenario.startsWith("natural") ? "\u652f\u4ed8\u4e3b\u7ebf\u90a3\u4e2a" : "2";
    const choice = {
      id: "choice-a",
      version: 3,
      source_input_id: "source",
      input_revision: 1,
      outcome: "Reconcile totals",
      state: "needs_choice",
      candidates: [
        { id: "a", name: "ledger", root_path: "/main/ledger" },
        { id: "b", name: "ledger", root_path: "/lab/ledger", aliases: ["\u652f\u4ed8\u4e3b\u7ebf"] },
      ],
    };
    let registered = false;
    let releaseAnswer: (() => void) | undefined;
    bridge.request.mockImplementation(async (op) => {
      if (op === "getHyperAgent") return reply({ database_epoch: "epoch" });
      if (op === "listHyperObjectives")
        return reply({ items: [{ id: "o", title: "Check the ledger" }] });
      if (op === "getHyperObjective")
        return reply({
          id: "o",
          intent: "active",
          version: 2,
          input_revision: 1,
          planning: { status: "proposed" },
        });
      if (op === "listHyperObjectiveInputs")
        return reply({
          items: [
            { id: "source", text: "Check the ledger", input_revision: 1 },
          ],
        });
      if (op === "listHyperTargetResolutions")
        return reply({
          items: [
            registered
              ? {
                  ...choice,
                  state: "registered",
                  work_item_id: "item",
                  workspace: choice.candidates[1],
                  answer_text: answer,
                }
              : choice,
            ...(scenario.endsWith("two questions")
              ? [{ ...choice, id: "choice-b", outcome: "Check receipts" }]
              : []),
          ],
        });
      if (op === "answerHyperTargetResolution") {
        const first = !registered;
        registered = true;
        if (scenario === "lost response" && first)
          throw Error("Lost response after commit");
        if (scenario === "navigate and edit")
          await new Promise<void>((resolve) => {
            releaseAnswer = resolve;
          });
        return reply({
          ...choice,
          objective_id: "o",
          state: "registered",
          work_item_id: "item",
        });
      }
      return reply({});
    });
    const { context } = setup();
    fireEvent.click(
      await screen.findByRole("button", { name: "Objective history" }),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Check the ledger" }),
    );
    await screen.findAllByText("/lab/ledger");
    fireEvent.change(
      screen.getByRole("textbox", { name: "Message HyperAgent" }),
      { target: { value: answer } },
    );
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    if (scenario.endsWith("two questions")) {
      await screen.findByText("Choose which question to answer.");
      expect(
        bridge.request.mock.calls.some(
          ([op]) =>
            op === "submitHyperObjectiveInput" ||
            op === "answerHyperTargetResolution",
        ),
      ).toBe(false);
      fireEvent.click(
        screen.getAllByRole("button", { name: "Reply to this question" })[0],
      );
      expect(
        (
          screen.getByRole("textbox", {
            name: "Message HyperAgent",
          }) as HTMLTextAreaElement
        ).value,
      ).toBe(answer);
      fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    }
    if (scenario === "navigate and edit") {
      await waitFor(() => expect(releaseAnswer).toBeDefined());
      fireEvent.click(
        screen.getByRole("button", { name: "Workspace directory" }),
      );
      fireEvent.click(
        screen.getByRole("button", { name: "Objective conversation" }),
      );
      fireEvent.change(
        await screen.findByRole("textbox", { name: "Message HyperAgent" }),
        { target: { value: "A newer unsent message" } },
      );
      await act(async () => {
        releaseAnswer?.();
      });
      fireEvent.click(
        screen.getByRole("button", { name: "Workspace directory" }),
      );
      fireEvent.click(
        screen.getByRole("button", { name: "Objective conversation" }),
      );
      expect(
        (
          (await screen.findByRole("textbox", {
            name: "Message HyperAgent",
          })) as HTMLTextAreaElement
        ).value,
      ).toBe("A newer unsent message");
    }
    if (scenario === "lost response") {
      await screen.findByText("Lost response after commit");
      act(() =>
        context.api.refresh("listHyperTargetResolutions", {
          objective_id: "o",
        }),
      );
      await screen.findByText("Work item registered");
      fireEvent.click(screen.getByRole("button", { name: "Retry submission" }));
      await waitFor(() => {
        const attempts = bridge.request.mock.calls.filter(
          ([op]) => op === "answerHyperTargetResolution",
        );
        expect(attempts).toHaveLength(2);
        expect(attempts[0][1]).toEqual(attempts[1][1]);
      });
    }
    await waitFor(() =>
      expect(bridge.request).toHaveBeenCalledWith(
        "answerHyperTargetResolution",
        {
          path: { objective_id: "o", resolution_id: "choice-a" },
          headers: { "If-Match": '"3"', "Idempotency-Key": expect.any(String) },
          body: { database_epoch: "epoch", text: answer },
        },
      ),
    );
    await screen.findByText("Work item registered");
    expect(
      bridge.request.mock.calls.some(
        ([op]) => op === "submitHyperObjectiveInput",
      ),
    ).toBe(false);
  },
);

it("loads user model choices on demand and saves the global choice with its revision", async () => {
  const state = {
    database_epoch: "model-epoch",
    config_revision: 3,
    coordinator_model_ref: null,
    effective_model_ref: "user/first",
    model_status: "ready",
  };
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "getHyperAgent") return reply(state);
    if (operation === "listProviders")
      return reply({
        items: [
          {
            id: "provider-two",
            enabled: true,
            definition: { name: "Desk", model_profiles: [{ name: "second" }] },
          },
        ],
      });
    return reply({});
  });
  setup();
  const picker = await screen.findByRole("button", {
    name: "Coordination model",
  });
  expect(picker.textContent).toContain("first");
  expect(bridge.request.mock.calls.some(([op]) => op === "listProviders")).toBe(
    false,
  );
  fireEvent.click(picker);
  fireEvent.click(await screen.findByRole("option", { name: "second · Desk" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("updateHyperAgent", {
      body: {
        database_epoch: "model-epoch",
        coordinator_model_ref: "provider-two/second",
      },
      headers: { "If-Match": '"3"', "Idempotency-Key": expect.any(String) },
    }),
  );
  expect(bridge.request).toHaveBeenCalledWith("listProviders", {
    query: { limit: 100 },
  });
});

it("shows a proposal beside its source message and the reason another decision was blocked", async () => {
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "history" });
    if (op === "listHyperObjectives")
      return reply({ items: [{ id: "o", title: "Review totals" }] });
    if (op === "getHyperObjective")
      return reply({
        id: "o",
        title: "Review totals",
        intent: "active",
        version: 5,
      });
    if (op === "listHyperObjectiveInputs")
      return reply({
        items: [
          {
            id: "newer",
            text: "Recheck",
            delivery_state: "blocked",
            planning: {
              status: "blocked",
              reason: "required_source_route_denied",
            },
          },
          {
            id: "first",
            text: "Compare counts",
            delivery_state: "proposed",
            planning: {
              status: "proposed",
              model_ref: "provider_17/first",
              provider_name: "Desk",
              plan: {
                summary: "Review both reports",
                proposals: [
                  {
                    outcome: "Reconcile totals",
                    workspace_reference: "Ledger",
                  },
                ],
              },
            },
          },
        ],
      });
    return reply({});
  });
  setup();
  fireEvent.click(
    await screen.findByRole("button", { name: "Objective history" }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Review totals" }));
  const first = (await screen.findByText("Compare counts")).closest("article");
  expect(first?.textContent).toContain("Reconcile totals");
  expect(first?.textContent).toContain("first · Desk");
  expect(first?.textContent).not.toContain("provider_17");
  expect(first?.querySelector('[title="provider_17/first"]')).not.toBeNull();
  expect(first?.textContent).toContain("Ledger");
  expect(screen.getByText("Recheck").closest("article")?.textContent).toContain(
    "Earlier messages are restricted to their original model route.",
  );
});

it("reads the current stop state when a previously viewed objective is opened again", async () => {
  let intent = "active";
  const objective = () => ({
    id: "revisited",
    title: "Check refunds",
    version: intent === "active" ? 1 : 2,
    intent,
    closure: "open",
    work_item_count: 0,
    unassigned_required: 1,
  });
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "revisit" });
    if (op === "listHyperObjectives") return reply({ items: [objective()] });
    if (op === "getHyperObjective") return reply(objective());
    return reply({ items: [] });
  });
  setup();
  async function open() {
    fireEvent.click(
      await screen.findByRole("button", { name: "Objective history" }),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Check refunds" }),
    );
  }
  await open();
  await screen.findByRole("button", { name: "Pause coordination" });
  fireEvent.click(screen.getByRole("button", { name: "New objective" }));
  intent = "stopped";
  await open();
  await screen.findByText("This objective was stopped.");
  expect(screen.queryByRole("textbox", { name: "Message HyperAgent" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
  expect(screen.getByRole("button", { name: "New objective" })).toBeTruthy();
});

it("retries the same global submission after a lost response and opens its durable message on restart", async () => {
  const original = "  Compare the two contracts.\n";
  const objective = {
    id: "obj",
    title: "Compare the two contracts.",
    intent: "active",
    closure: "open",
    work_item_count: 0,
    unassigned_required: 1,
    version: 1,
  };
  const keys: string[] = [];
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "getHyperAgent")
      return reply({ database_epoch: "original-epoch" });
    if (operation === "listHyperObjectives")
      return reply({ items: keys.length ? [objective] : [] });
    if (operation === "getHyperObjective") return reply(objective);
    if (operation === "listHyperObjectiveInputs")
      return reply({
        items: [
          {
            id: "i1",
            input_revision: 1,
            issuer_kind: "user",
            text: original,
            delivery_state: "pending",
          },
        ],
      });
    if (operation !== "createHyperObjective")
      throw Error("Unexpected workspace operation");
    expect(options.body).toEqual({
      text: original,
      database_epoch: "original-epoch",
    });
    keys.push(options.headers["Idempotency-Key"]);
    if (keys.length === 1) throw Error("Response lost");
    return reply({
      objective_id: "obj",
      input_id: "i1",
      input_revision: 1,
      version: 1,
    });
  });
  const { context, view } = setup();
  const editor = await screen.findByRole("textbox", {
    name: "Message HyperAgent",
  });
  fireEvent.change(editor, { target: { value: original } });
  fireEvent.keyDown(editor, { key: "Enter", shiftKey: true });
  expect(keys).toEqual([]);
  fireEvent.keyDown(editor, { key: "Enter" });
  await screen.findByText("Response lost");
  fireEvent.click(screen.getByRole("button", { name: "Retry submission" }));
  await screen.findByRole("button", { name: "Pause coordination" });
  expect(keys).toHaveLength(2);
  expect(keys[1]).toBeTruthy();
  expect(keys[1]).toBe(keys[0]);
  expect(context.selectWorkspace).not.toHaveBeenCalled();
  cleanup();
  render(view());
  await waitFor(() =>
    expect(screen.getByRole("log").textContent).toContain(original),
  );
  expect(keys).toHaveLength(2);
});

it("keeps the new conversation draft separate while browsing another objective and its directory", async () => {
  const other = {
    id: "other",
    conversation_id: "receipt-chat",
    title: "Inspect receipts",
    version: 4,
    intent: "paused",
    closure: "open",
    work_item_count: 0,
    unassigned_required: 1,
  };
  const chat = { id: "receipt-chat", title: "Receipt audit", latest_objective_id: "other", objective_count: 1 };
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "getHyperAgent")
      return reply({ database_epoch: "current" });
    if (operation === "listHyperObjectives") return reply({ items: [other] });
    if (operation === "listHyperConversations") return reply({ items: [chat] });
    if (operation === "getHyperConversation") return reply(chat);
    if (operation === "getHyperObjective") return reply(other);
    if (
      [
        "listHyperWorkspaces",
        "listHyperAgents",
        "listHyperObjectiveInputs",
      ].includes(operation)
    )
      return reply({ items: [] });
    throw Error("Unexpected mutation");
  });
  setup();
  const editor = () =>
    screen.getByRole("textbox", { name: "Message HyperAgent" });
  await screen.findByRole("textbox", { name: "Message HyperAgent" });
  fireEvent.change(editor(), { target: { value: "A new objective draft" } });
  fireEvent.click(screen.getByRole("button", { name: "Objective history" }));
  fireEvent.click(
    await screen.findByRole("button", { name: /Inspect receipts/ }),
  );
  expect((editor() as HTMLTextAreaElement).value).toBe("");
  fireEvent.change(editor(), { target: { value: "A separate follow-up" } });
  fireEvent.click(screen.getByRole("button", { name: "Workspace directory" }));
  await screen.findByRole("region", { name: "Workspaces" });
  fireEvent.click(
    screen.getByRole("button", { name: "Objective conversation" }),
  );
  expect((editor() as HTMLTextAreaElement).value).toBe("A separate follow-up");
  fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
  expect((editor() as HTMLTextAreaElement).value).toBe("A new objective draft");
});

it("reloads the database epoch on same-address reconnect and isolates the original draft", async () => {
  let epoch = "before-restore";
  const sends: unknown[] = [];
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "getHyperAgent") return reply({ database_epoch: epoch });
    if (operation === "createHyperObjective") {
      sends.push(options.body);
      throw Error("Service busy");
    }
    return reply({ items: [] });
  });
  const { context } = setup();
  const first = await screen.findByRole("textbox", {
    name: "Message HyperAgent",
  });
  fireEvent.change(first, {
    target: { value: "Private draft from the old database" },
  });
  epoch = "after-restore";
  act(() => context.api.clear());
  const second = await screen.findByRole("textbox", {
    name: "Message HyperAgent",
  });
  expect((second as HTMLTextAreaElement).value).toBe("");
  fireEvent.change(second, { target: { value: "A new decision" } });
  fireEvent.keyDown(second, { key: "Enter" });
  await screen.findByText("Service busy");
  expect(sends).toEqual([
    { text: "A new decision", database_epoch: "after-restore" },
  ]);
});

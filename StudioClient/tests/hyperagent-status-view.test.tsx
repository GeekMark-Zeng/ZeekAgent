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
import { DeliveryChecklist } from "../src/features/hyperagent/DeliveryChecklist";
import { SynthesisCard } from "../src/features/hyperagent/DeliveryCards";
import { DeliveryReceipt } from "../src/features/hyperagent/DeliveryReceipt";
import { InputHistory, ObjectiveConversation } from "../src/features/hyperagent/ObjectiveConversation";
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

it("opens the exact peer reply on a signed per-workspace outcome and hides stale peer links", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  const peer = { task_id: "roster-task", workspace_name: "Roster", workspace_id: "roster-w", session_id: "roster-s",
    run_id: "roster-r", generation: 2, message_id: "roster-m", message_digest: "bound", message_version: 4 };
  const reply = { id: "ledger-m", kind: "delivery", task_id: "ledger-task", workspace_name: "Ledger" };
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [
    { id: "verified", requirement: "Verify independently", state: "local_verified", reply, peer_evidence: [peer] },
    { id: "stale", requirement: "Previous acceptance", state: "evidence_stale", reply, peer_evidence: [peer] },
  ] } });
  render(<PreferencesProvider><ClientTestContext value={context}>
    <DeliveryReceipt current goal="goal" receipt={{ id: "signed", outcome_count: 2 }} />
  </ClientTestContext></PreferencesProvider>);
  const link = await screen.findByRole("button", { name: /Roster.*Open final reply/ });
  fireEvent.click(link);
  expect(context.selectWorkspace).toHaveBeenCalledWith("roster-w");
  expect(context.selectSession).toHaveBeenCalledWith("roster-s", {
    kind: "message", id: "roster-m", version: 4, digest: "bound", runId: "roster-r", generation: 2,
  });
  const stale = screen.getByText("Previous acceptance").closest("li")!;
  expect(within(stale).queryByRole("button", { name: /Open final reply/ })).toBeNull();
});

it("updates an open checklist when one workspace verifies its outcome", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  let verified = false;
  bridge.request.mockImplementation(async () => ({
    status: 200, headers: {}, data: { items: [
      { id: "north", text: "Inspect North",
        state: verified ? "local_verified" : "awaiting_evidence", participants: [] },
      { id: "west", text: "Inspect West", state: "awaiting_evidence", participants: [] },
    ] },
  }));
  render(<PreferencesProvider><ClientTestContext value={context}>
    <DeliveryChecklist goal="release" revision="2:2" />
  </ClientTestContext></PreferencesProvider>);
  const checklist = screen.getByRole("button", { name: "Delivery checklist" });
  fireEvent.click(checklist);
  const north = (await screen.findByText("Inspect North")).closest("li")!;
  const west = screen.getByText("Inspect West").closest("li")!;
  expect(within(north).getByText("Awaiting verification evidence")).toBeTruthy();
  const updates = new EventRefresh(context.api);
  try {
    verified = true;
    updates.accept({ type: "hyper.objective.changed", payload: { objective_id: "release", version: 9 },
      sequence: 1, event_id: "partial-proof", timestamp: "" });
    expect(await within(north).findByText("Local verification passed")).toBeTruthy();
    expect(within(west).getByText("Awaiting verification evidence")).toBeTruthy();
    expect(checklist.getAttribute("aria-expanded")).toBe("true");
  } finally {
    updates.dispose();
  }
});

it("opens the exact user correction for a replaced requirement", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const correction = "Replace the winter receipt with a delivery receipt.";
  bridge.request.mockImplementation(async (op, options) => {
    let items: Record<string, unknown>[] = [];
    if (op === "listHyperRequirements") {
      items = [{ id: "winter", text: "Publish the winter receipt.", state: "replaced", required: false,
        replacement_input_id: "edit-receipt", replacement_input_revision: 2, participants: [] }];
    } else if (op === "listHyperObjectiveInputs" && options.path.objective_id === "ledger" &&
      options.query.input_revision === 2) {
      items = [{ id: "edit-receipt", input_revision: 2, text: correction }];
    }
    return { status: 200, headers: {}, data: { items } };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext({})}>
    <DeliveryChecklist goal="ledger" revision="2:2" />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Delivery checklist" }));
  const replaced = (await screen.findByText("Publish the winter receipt.")).closest("li")!;
  expect(replaced.textContent).toContain("Replaced by instruction 2");
  expect(replaced.textContent).not.toContain("Optional");
  const view = within(replaced).getByRole("button", { name: "View replacement instruction" });
  expect(view.getAttribute("aria-expanded")).toBe("false");
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperObjectiveInputs")).toBe(false);
  fireEvent.click(view);
  expect(await within(replaced).findByText(correction)).toBeTruthy();
});

it("keeps each requirement's evidence and pinned reply with its own checklist item", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  bridge.request.mockImplementation(async (op, args) => {
    const ids = ["North", "South"];
    const data = op === "listHyperRequirements" ? { items: ids.map(id => ({
      id, text: "Audit " + id, state: "local_verified", participants: [], evidence: {
        task_id: id, run_id: id + "-run", generation: 2, message_id: id + "-reply", message_version: 3,
        message_digest: id + "-digest", check: id === "South" ? "acceptance" : id + " evidence",
      },
    })) } : {
      id: args.path.task_id, session_id: args.path.task_id + "-session", workspace_id: args.path.task_id,
      run_id: args.path.task_id + "-run", execution: { generation: 2 },
    };
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={context}>
    <DeliveryChecklist goal="release" revision="1" initiallyOpen />
  </ClientTestContext></PreferencesProvider>);
  const north = within(await screen.findByRole("listitem", { name: "Audit North" }));
  const south = within(screen.getByRole("listitem", { name: "Audit South" }));
  fireEvent.click(south.getByRole("button", { name: "View evidence" }));
  expect(south.getByText("Task acceptance")).toBeTruthy();
  expect(north.queryByText("North evidence")).toBeNull();
  fireEvent.click(await south.findByRole("button", { name: "Open final reply" }));
  expect(context.selectSession).toHaveBeenCalledWith("South-session", {
    kind: "message", id: "South-reply", version: 3, digest: "South-digest", runId: "South-run", generation: 2,
  });
});

it("shortens typographically quoted paths in a card and restores its exact source text", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const root = "C:/work/" + "candidate-release/".repeat(4);
  const original = "Compare \u201c" + root + "audit/baseline.csv\u201d with \u2018" +
    root + "audit/candidate.csv\u2019.";
  const compact = "Compare \u201c\u2026/audit/baseline.csv\u201d with \u2018\u2026/audit/candidate.csv\u2019.";
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [
    { id: "files", text: original, state: "awaiting_evidence", participants: [] },
  ] } });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <DeliveryChecklist goal="audit" revision="1" initiallyOpen />
  </ClientTestContext></PreferencesProvider>);
  const card = within(await screen.findByRole("listitem", { name: original }));
  expect(card.getByText(compact)).toBeTruthy();
  fireEvent.click(card.getByRole("button", { name: "Show full paths" }));
  expect(card.getByText(original)).toBeTruthy();
  fireEvent.click(card.getByRole("button", { name: "Shorten paths" }));
  expect(card.getByText(compact)).toBeTruthy();
});

it("shows a blocked coordinator decision and keeps the original requirements legible on expansion", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><SynthesisCard decision={{
    status: "blocked", reason: "synthesis_missing_requirement",
    requirements: ["Reconcile balances.", "Assess rollback."],
  }} /></PreferencesProvider>);
  const toggle = screen.getByText("Coordinator decision · HyperAgent").closest("summary")!;
  expect(within(toggle).getByText("The decision omits a requested deliverable")).toBeTruthy();
  expect(toggle.parentElement?.hasAttribute("open")).toBe(false);
  fireEvent.click(toggle);
  expect(toggle.parentElement?.hasAttribute("open")).toBe(true);
  expect(screen.getByText("Reconcile balances. Assess rollback.").textContent)
    .toBe("Reconcile balances.\nAssess rollback.");
  expect(screen.queryByText("Coordinator verification passed")).toBeNull();
});

it("separates optional work without a receipt from the verified delivery count", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async op => ({
    status: 200, headers: {}, data: { items: op === "listHyperRequirements"
      ? [{ id: "cover", text: "Add a cover", required: false, state: "unassigned", participants: [] }]
      : [{ id: "cover", requirement: "Add a cover", required: false, state: "optional_not_delivered" }] },
  }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <DeliveryReceipt goal="release" current receipt={{ id: "notice", outcome_count: 2, unverified_optional_count: 1 }} />
    <DeliveryChecklist goal="release" revision="1" />
  </ClientTestContext></PreferencesProvider>);
  expect(await screen.findByText("Optional · Not delivered")).toBeTruthy();
  expect(screen.getByRole("button", { name: /2 verified outcomes.*1 optional not delivered/ })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Open final reply" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Delivery checklist" }));
  expect(await screen.findByText("Optional · No acceptance owner")).toBeTruthy();
});

it("opens the verified workspace reply from the final summary and loads historical outcomes on demand", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const selectWorkspace = vi.fn();
  const selectSession = vi.fn();
  const fetched: string[] = [];
  bridge.request.mockImplementation(async (op, args) => {
    let data: unknown = { items: [] };
    if (op === "listHyperObjectiveInputs") data = { items: [
      { id: "note", input_revision: 2, issuer_kind: "user", text: "In the final summary, list versions.",
        delivery_state: "delivery_reporting", reporting: { fields: ["versions"], notes: [] } },
      { id: "original", input_revision: 1, issuer_kind: "user", text: "Inspect the release.",
        completions: [
          { id: "current", outcome_count: 1, joint_reports: [], reporting: { fields: ["versions"], notes: ["PORT"] } },
          { id: "historical", outcome_count: 1, joint_reports: [] },
        ] },
    ] };
    if (op === "listHyperDeliveryOutcomes") {
      const delivery = args.path.delivery_id;
      expect(args.path.objective_id).toBe("goal");
      fetched.push(delivery);
      data = { items: [delivery === "current" ? {
        id: "r1", requirement: "Check the west release.", state: "local_verified", check: "inspection",
        verification_summary: "Release checked on Windows only.", snapshot_digest: "f".repeat(64),
        reply: { id: "msg", kind: "delivery", workspace_id: "west", workspace_name: "West",
          session_id: "session", run_id: "run", version: 3, generation: 2, digest: "pinned" },
      } : { id: "old", requirement: "Check the earlier release.", state: "evidence_stale" }] };
    }
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext({ selectWorkspace, selectSession })}>
    <InputHistory id="goal" epoch="epoch" onLatest={0} currentCompletion="current" />
  </ClientTestContext></PreferencesProvider>);
  expect(await screen.findByText("Release checked on Windows only.")).toBeTruthy();
  expect(screen.getByText("Final report instructions saved")).toBeTruthy();
  const current = screen.getByText("Objective delivered").closest("section")!;
  expect(within(current).getByText("PORT")).toBeTruthy();
  expect(within(current).getByText("Reply v3")).toBeTruthy();
  fireEvent.click(within(current).getByRole("button", { name: /Open final reply/ }));
  expect(selectWorkspace).toHaveBeenCalledWith("west");
  expect(selectSession).toHaveBeenCalledWith("session", {
    kind: "message", id: "msg", version: 3, digest: "pinned", runId: "run", generation: 2,
  });
  expect(fetched).toEqual(["current"]);
  const old = screen.getByText("Previously delivered").closest("section")!;
  const disclosure = within(old).getByRole("button", { name: /verified outcomes/ });
  expect(disclosure.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(disclosure);
  expect(await within(old).findByText("Check the earlier release.")).toBeTruthy();
  expect(within(old).queryByRole("button", { name: /Open final reply/ })).toBeNull();
  expect(fetched).toEqual(["current", "historical"]);
});

it("keeps source versions in the individual outcome and opens them when the report requests versions", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [
    { id: "audit", requirement: "Reconcile the ledger", state: "local_verified",
      snapshot_digest: "a".repeat(64), verification_summary: "Totals matched the source." },
    { id: "restore", requirement: "Check the restore", state: "evidence_stale", snapshot_digest: "b".repeat(64) },
  ] } });
  const view = (id: string, fields: string[]) => (
    <PreferencesProvider><ClientTestContext value={context}>
      <DeliveryReceipt key={id} goal="audit" current receipt={{ id, outcome_count: 1, reporting: { fields } }} />
    </ClientTestContext></PreferencesProvider>
  );
  const page = render(view("first", []));
  const audit = within(await screen.findByRole("listitem", { name: "Reconcile the ledger" }));
  expect(audit.getByText("Totals matched the source.")).toBeTruthy();
  const versions = audit.getByText("Source versions", { selector: "summary" });
  expect(versions.closest("details")?.open).toBe(false);
  fireEvent.click(versions);
  expect(versions.closest("details")?.open).toBe(true);
  expect(audit.getByText("Snapshot " + "a".repeat(12))).toBeTruthy();
  const stale = within(screen.getByRole("listitem", { name: "Check the restore" }));
  expect(stale.getByText("Evidence needs rechecking")).toBeTruthy();
  expect(stale.queryByText("Source versions")).toBeNull();
  page.rerender(view("second", ["versions"]));
  const requested = within(await screen.findByRole("listitem", { name: "Reconcile the ledger" }));
  expect(requested.getByText("Source versions", { selector: "summary" }).closest("details")?.open).toBe(true);
});

it("shows when a targeted settings decision takes effect under its original message", async () => {
  const goal = "updates";
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const reply = (data: unknown) => ({ status: 200, headers: {}, data });
  bridge.request.mockImplementation(async (op) => {
    if (op === "listHyperObjectiveInputs") return reply({ items: [{
      id: "adjust", issuer_kind: "user", input_revision: 2, text: "Change the ledger model.",
      delivery_state: "work_item_settings",
      setting_changes: [{
        task_id: "ledger-task", task_title: "Inspect June totals", objective_id: goal, settings_revision: 2,
        requested_settings: {
          model_ref: "first/alternate", reasoning_effort: "high", permission_level: "workspace_readonly",
        },
        model_effect: "next_turn", permission_effect: "next_tool", run_id: "original",
      }],
    }] });
    return reply({ items: [] });
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <InputHistory id={goal} epoch="local" onLatest={0} />
  </ClientTestContext></PreferencesProvider>);
  const article = (await screen.findByText("Change the ledger model.")).closest("article")!;
  expect(within(article).getByText("Next Run model")).toBeTruthy();
  expect(article.textContent).toContain("first/alternate");
  expect(article.textContent).toContain("high");
  expect(within(article).getByText("Permission from the next tool call")).toBeTruthy();
  expect(within(article).getByText("Workspace read-only")).toBeTruthy();
  fireEvent.click(within(article).getByRole("button", { name: "Inspect June totals" }));
  await waitFor(() => expect(bridge.request.mock.calls.some(([op, options]) =>
    op === "getHyperTask" && options.path.task_id === "ledger-task")).toBe(true));
});

it("shows continuing and newly included recipients on the message that addressed both", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const mixed = "Check the ledger and continue the manifest.";
  bridge.request.mockImplementation(async (op, args) => {
    let data: unknown = { items: [] };
    if (op === "listHyperObjectiveInputs") data = { items: [
      { id: "two", text: mixed, input_revision: 2, issuer_kind: "user", delivery_state: "addressed",
        additional_targets_plan_revision: 1, deliveries: [
          { work_item_id: "item", workspace_name: "West", outcome: "Existing recipient", state: "delivered" },
        ] },
      { id: "one", text: "Initial work", input_revision: 1, issuer_kind: "user" },
    ] };
    if (op === "listHyperTargetResolutions" && Number(args.query.input_revision) === 2) data = { items: [
      { id: "private", version: 1, state: "needs_choice", existing_task_required: true,
        source_input_id: "two", source_input_revision: 2, input_revision: 1, outcome: "Continue the manifest",
        workspace: { id: "east", name: "East", root_path: "/east" } },
    ] };
    if (op === "listHyperAdoptionCandidates") data = { items: [
      { run_id: "run-one", development_id: "development-45", goal: "Original manifest",
        source_version: "proof", workspace_id: "east", run_status: "succeeded" },
    ] };
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <InputHistory id="goal" epoch="epoch" onLatest={0} revision={1} canSelectOriginal />
  </ClientTestContext></PreferencesProvider>);
  const turn = (await screen.findByText(mixed)).closest("article")!;
  expect(within(turn).getByText("Existing recipient")).toBeTruthy();
  expect(await within(turn).findByRole("radio", { name: /Original manifest/ })).toBeTruthy();
  expect(within(screen.getByText("Initial work").closest("article")!)
    .queryByText("Continue the manifest")).toBeNull();
});

it("opens a recipient notification at its original message without fetching unrelated input text", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  let resolveTarget!: (value: unknown) => void;
  const target = new Promise(resolve => { resolveTarget = resolve; });
  const revisions: number[] = [];
  bridge.request.mockImplementation(async (op, args) => {
    if (op === "listHyperTargetResolutions") return target;
    let data: unknown = { items: [] };
    if (op === "listHyperObjectiveInputs") {
      revisions.push(args.query.input_revision);
      data = { items: [{ id: "mixed", input_revision: 4, issuer_kind: "user", text: "Follow the shipment",
        delivery_state: "addressed", additional_targets_plan_revision: 1 }] };
    }
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ObjectiveConversation id="goal" scope="server" epoch="epoch" canSend={false}
      detail={{ id: "goal", intent: "paused", input_revision: 4, planning: { input_revision: 1, status: "proposed" } }}
      select={() => {}} clearFocus={() => {}} focus={{ kind: "target", id: "choice" }} />
  </ClientTestContext></PreferencesProvider>);
  await act(async () => resolveTarget({ status: 200, headers: {}, data: { items: [
    { id: "choice", source_input_revision: 4, input_revision: 1, state: "needs_choice",
      existing_task_required: true, outcome: "Review the shipment", workspace: { name: "Depot" } },
  ] } }));
  const article = (await screen.findByText("Follow the shipment")).closest("article")!;
  expect(await within(article).findByText("Review the shipment")).toBeTruthy();
  expect(within(article).getByText("Awaiting original task selection")).toBeTruthy();
  expect(revisions).toEqual([4]);
});

it("keeps keyboard focus outside history when the user tabs away before objectives load", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  let finish!: (value: unknown) => void;
  const pending = new Promise(resolve => { finish = resolve; });
  bridge.request.mockImplementation(async op => {
    if (op === "listHyperObjectives") return pending;
    return { status: 200, headers: {}, data: op === "getHyperAgent" ? { database_epoch: "focus" } : { items: [] } };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  const trigger = await screen.findByRole("button", { name: "Objective history" });
  trigger.focus();
  fireEvent.click(trigger);
  screen.getByRole("button", { name: "Close history" }).focus();
  const outside = screen.getByRole("button", { name: "Workspace directory" });
  await act(async () => {
    outside.focus();
    finish({ status: 200, headers: {}, data: { items: [{ id: "later", title: "Late objective" }] } });
  });
  expect(document.activeElement).toBe(outside);
  expect(trigger.getAttribute("aria-expanded")).toBe("false");
});

it("distinguishes same-title objectives by their recorded state and creation date before opening one", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const items = [
    { id: "paused", title: "Release check", intent: "paused", closure: "open", created_at: "2026-06-12T12:00:00Z" },
    { id: "done", title: "Release check", intent: "active", closure: "completed", created_at: "2026-06-10T12:00:00Z" },
  ];
  bridge.request.mockImplementation(async (op, options) => {
    let data: unknown = { items: [] };
    if (op === "getHyperAgent") data = { database_epoch: "history-states" };
    if (op === "listHyperObjectives") data = { items };
    if (op === "getHyperObjective") data = items.find(item => item.id === options.path.objective_id);
    return { status: 200, headers: {}, data };
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  const trigger = await screen.findByRole("button", { name: "Objective history" });
  fireEvent.click(trigger);
  const history = await screen.findByRole("region", { name: "Objective history" });
  const paused = await within(history).findByRole("button", { name: "Release check", description: /Paused.*Jun.*12/ });
  const delivered = within(history).getByRole("button", { name: "Release check", description: /delivered.*Jun.*10/i });
  expect(within(paused).getByText("Paused")).toBeTruthy();
  expect(within(delivered).getByText("Objective delivered")).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => op === "getHyperObjective")).toBe(false);
  await waitFor(() => expect(document.activeElement).toBe(paused));
  fireEvent.keyDown(paused, { key: "ArrowDown" });
  expect(document.activeElement).toBe(delivered);
  fireEvent.click(delivered);
  await waitFor(() => expect(bridge.request.mock.calls.some(([op, args]) =>
    op === "getHyperObjective" && args.path.objective_id === "done")).toBe(true));
  expect(document.activeElement).toBe(trigger);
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
              basis: "binding",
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
  expect(screen.getByText("Confirmed in the previous plan")).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "Continue an existing task" }),
  ).toBeTruthy();
});

it("identifies the destination of a new session task without offering to take over another development", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <WorkspaceTargets rows={[{ id: "choice", version: 1, basis: "existing_session", state: "registered",
      original_execution_ref: "session-original", outcome: "Inspect the berth", workspace: { name: "Port" },
    }]} enabled choose={vi.fn()} adoptionScope={{ objective: "goal", epoch: "db" }} />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByText("Inspect the berth").closest("summary")!);
  expect(await screen.findByText("New task in this session")).toBeTruthy();
  expect(screen.getByText("session-original")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Continue an existing task" })).toBeNull();
});

it("shows eligible original tasks immediately after the workspace is confirmed", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const guide = {
    run_id: "previous-run", source_version: "receipt", workspace_id: "atlas", workspace_name: "Atlas",
    development_id: "development-41", session_id: "chat-41", goal: "Inspect the old note", run_status: "succeeded",
  };
  bridge.request.mockImplementation(async op => ({
    status: 200, headers: {}, data: op === "listHyperAdoptionCandidates" ? { items: [guide] } : {},
  }));
  render(
    <PreferencesProvider><ClientTestContext value={clientContext()}>
      <WorkspaceTargets rows={[{
        id: "selection", version: 3, objective_id: "goal", state: "needs_choice", candidates: [],
        existing_task_required: true, work_item_id: null, workspace: { id: "atlas", name: "Atlas", root_path: "C:/Atlas" },
        outcome: "Recheck the note",
      }]} enabled choose={vi.fn()} adoptionScope={{ objective: "goal", epoch: "epoch" }} />
    </ClientTestContext></PreferencesProvider>,
  );
  expect(await screen.findByRole("radio", { name: /Inspect the old note/ })).toBeTruthy();
  expect(screen.getByText("C:/Atlas")).toBeTruthy();
  expect(screen.queryByText("Which workspace should handle this?")).toBeNull();
  expect(screen.queryByText("Enter a more specific name or a full workspace path.")).toBeNull();
  expect(bridge.request.mock.calls.some(([op, args]) => op === "listHyperAdoptionCandidates" &&
    args.query.resolution_id === "selection" && args.query.workspace_id === "atlas")).toBe(true);
});

it("identifies the exact native reference when its original execution is unavailable", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const reference = "run_0123456789abcdef0123456789abcdef";
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: [] } });
  render(
    <PreferencesProvider><ClientTestContext value={clientContext()}>
      <WorkspaceTargets rows={[{
        id: "reference", version: 1, objective_id: "goal", state: "needs_choice",
        existing_task_required: true, original_execution_ref: reference,
        workspace: { id: "amber", name: "Amber", root_path: "/amber" }, outcome: "Check the count",
      }]} enabled choose={vi.fn()} adoptionScope={{ objective: "goal", epoch: "epoch" }} />
    </ClientTestContext></PreferencesProvider>,
  );
  expect(await screen.findByText("No eligible task matches this reference.")).toBeTruthy();
  expect(screen.getByText(reference)).toBeTruthy();
  expect(screen.queryByRole("radio")).toBeNull();
});

it("distinguishes tasks that share the original session title in the Chinese picker", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  const session = "session_0123456789abcdef0123456789abcdef";
  const candidates = ["First manifest", "Second manifest"].map((goal, index) => ({
    run_id: "run-" + index, goal, session_id: session, session_title: "First manifest",
    development_id: "development-" + index, workspace_id: "harbor", workspace_name: "Harbor",
    source_version: "revision-" + index, run_status: "succeeded",
  }));
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: { items: candidates } });
  render(
    <PreferencesProvider><ClientTestContext value={clientContext()}>
      <WorkspaceTargets rows={[{
        id: "scope", version: 1, objective_id: "goal", state: "needs_choice",
        existing_task_required: true, original_execution_ref: session,
        workspace: { id: "harbor", name: "Harbor", root_path: "/harbor" }, outcome: "Check the harbor",
      }]} enabled choose={vi.fn()} adoptionScope={{ objective: "goal", epoch: "epoch" }} />
    </ClientTestContext></PreferencesProvider>,
  );
  expect((await screen.findAllByRole("radio", { name: /First manifest/ })).length).toBe(1);
  expect(screen.getByRole("radio", { name: /Second manifest/ })).toBeTruthy();
  expect(screen.getByText("\u539f\u6267\u884c\u7f16\u53f7")).toBeTruthy();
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

it("opens a work card with its own evidence and keeps management behind a separate disclosure", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  const task = {
    id: "audit", objective_id: "release", workspace_id: "ledger", workspace_name: "Data",
    outcome: "Reconcile the two ledgers", activity: "execution_finished", session_id: "source", run_id: "run",
    input_revision: 2, management_state: "managed", execution: {
      generation: 1, verification_strategy: "standard",
      delivery: { verification_status: "completed", message_id: "reply" },
      checks: [{ name: "acceptance", status: "passed" }, { name: "Ledger totals", status: "passed" }],
    },
  };
  const other = { id: "handoff", workspace_name: "Ops", outcome: "Document the handoff", activity: "ready" };
  bridge.request.mockImplementation(async op => ({
    status: 200, headers: {}, data: op === "listHyperTasks" ? { items: [task, other] }
      : op === "getHyperTask" ? task : { database_epoch: "epoch", items: [] },
  }));
  render(<PreferencesProvider><ClientTestContext value={context}>
    <WorkItemQueue goal="release" revision={2} total={2} />
  </ClientTestContext></PreferencesProvider>);
  const card = within(await screen.findByRole("article", { name: task.outcome }));
  const toggle = card.getByRole("button", { name: /Reconcile the two ledgers/ });
  fireEvent.click(toggle);
  const result = within(await card.findByRole("region", { name: "Workspace execution" }));
  expect(result.getByText("Task acceptance")).toBeTruthy();
  expect(result.getByText("Ledger totals")).toBeTruthy();
  const settings = card.getByText("Execution settings and controls", { selector: "summary" });
  expect(settings.closest("details")?.open).toBe(false);
  fireEvent.click(settings);
  expect(settings.closest("details")?.open).toBe(true);
  expect(card.getByText("Source revision")).toBeTruthy();
  fireEvent.click(result.getByRole("button", { name: "Open final reply" }));
  expect(context.selectWorkspace).toHaveBeenCalledWith("ledger");
  expect(context.selectSession).toHaveBeenCalledWith("source", expect.objectContaining({
    kind: "message", id: "reply", runId: "run", generation: 1,
  }));
  fireEvent.click(toggle);
  expect(card.queryByRole("region", { name: "Workspace execution" })).toBeNull();
  expect(within(screen.getByRole("article", { name: other.outcome })).getByRole("button")
    .getAttribute("aria-expanded")).toBe("false");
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
  fireEvent.click(await screen.findByText("Technical details", { selector: "summary" }));
  const capacity = within(screen.getByRole("region", { name: "Shared execution slots" }));
  expect(capacity.getByText("0 of 1 occupied")).toBeTruthy();
  fireEvent.click(await screen.findByRole("button", { name: /Review the ledger.*Ready for dispatch/ }));
  await screen.findByText("Source revision");
  bridge.request.mockClear();
  occupied = true;
  const updates = new EventRefresh(context.api);
  try {
    updates.accept({ type: "run.status", run_id: "ordinary", session_id: "other", payload: { status: "running" },
      sequence: 1, event_id: "outside", timestamp: "" });
    await screen.findByRole("button", { name: /Review the ledger.*Waiting for an execution slot/ });
    expect(await capacity.findByText("1 of 1 occupied")).toBeTruthy();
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

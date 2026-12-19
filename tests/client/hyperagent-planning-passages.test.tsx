// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { CoordinationBasis } from "../../apps/studio/src/features/hyperagent/CoordinationContext";
import { PlanReceipt } from "../../apps/studio/src/features/hyperagent/PlanReceipt";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => { cleanup(); localStorage.clear(); vi.resetAllMocks(); });
const reply = (data: unknown) => ({ status: 200, headers: {}, data });

it("distinguishes separate workspace checks from a shared integration in the same plan", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const members = [{ task_id: "ledger", workspace_name: "Ledger" }, { task_id: "roster", workspace_name: "Roster" }];
  const original = { source_input_id: "s", participants: members, owner_task_id: "ledger" };
  bridge.request.mockResolvedValue(reply({ items: [
    { ...original, id: "local", text: "Check each workspace", state: "awaiting_evidence", separate_acceptance: true },
    { ...original, id: "joint", text: "Test the integration", state: "joint_evidence_required" },
  ] }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <PlanReceipt goal="g" input="s" revision={1} receipt={{ status: "proposed", summary: "Inspect the two workspaces" }}
      targets={members.map(member => ({ state: "registered", workspace_reference: member.workspace_name }))} />
  </ClientTestContext></PreferencesProvider>);
  expect((await screen.findByText("Per-workspace acceptance")).parentElement?.textContent).toContain("Check each workspace");
  const joint = screen.getByText("Joint acceptance").parentElement;
  expect(joint?.textContent).toContain("Test the integration");
  expect(joint?.textContent).not.toContain("Check each workspace");
});

it.each([
  ["en", "source_quotes_overlap", "cite overlapping parts of your instruction", "Technical details"],
  ["zh-CN", "source_quotes_overlap", "\u5f15\u7528\u4e86\u91cd\u53e0\u7684\u539f\u6587", "\u6280\u672f\u4fe1\u606f"],
  ["en", "model_timeout", "The provider request timed out", "Technical details"],
  ["en", "future_planning_reason", "Ask HyperAgent to revise the plan in this goal", "Technical details"],
])("explains a blocked %s plan for %s and keeps its exact reason available on demand", (language, reason, help, label) => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language }));
  render(<PreferencesProvider><PlanReceipt goal="harbor" input="source" revision={1}
    receipt={{ status: "blocked", reason }} /></PreferencesProvider>);
  expect(screen.getByText(help, { exact: false })).toBeTruthy();
  const code = screen.getByText(reason);
  const disclosure = code.closest("details");
  expect(disclosure?.open).toBe(false);
  fireEvent.click(screen.getByText(label));
  expect(disclosure?.open).toBe(true);
});

it("explains the accepted model change inside the decision sources", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockResolvedValue(reply({ context_epoch: 1, items: [] }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <CoordinationBasis goal="harbor" decision="plan" fallback={{
      from_model_ref: "desk/planner", model_ref: "local/standby", reason: "model_service_unavailable",
    }} />
  </ClientTestContext></PreferencesProvider>);
  expect(screen.queryByText("desk/planner")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Decision sources" }));
  expect(await screen.findByText("desk/planner")).toBeTruthy();
  expect(screen.getByText("local/standby")).toBeTruthy();
  expect(screen.getByText("The selected provider was temporarily unavailable.")).toBeTruthy();
});

it("opens only the verified passages and loads the complete original on demand", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperObjectiveContext") return reply({ context_epoch: 1, items: [
      { id: "receipt", model_ref: "desk/ledger", kind: "planning", source_count: 1 },
    ] });
    if (op === "listHyperContextSources") return reply({ items: [
      { kind: "user_input", resource_id: "original", input_id: "original", input_revision: 1,
        version: 1, included: true, available: true, has_planning_passages: true },
    ] });
    if (op === "listHyperContextInputPassages") return reply(options.query.cursor
      ? { input_id: "original", input_revision: 1, mode: "excerpts", items: [{ start: 38, end: 45, text: "Deliver" }] }
      : { input_id: "original", input_revision: 1, mode: "excerpts", items: [{ start: 0, end: 6, text: "Ledger" }],
        next_cursor: "second-passage" });
    if (op === "listHyperObjectiveInputs") return reply({ items: [
      { id: "original", input_revision: 1, text: "Ledger with unrelated archived notes. Deliver" },
    ] });
    return reply({ items: [] });
  });
  const context = clientContext();
  render(<PreferencesProvider><ClientTestContext value={context}>
    <CoordinationBasis goal="harbor" decision="original" />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Decision sources" }));
  fireEvent.click(await screen.findByRole("button", { name: /desk\/ledger/ }));
  fireEvent.click(await screen.findByRole("button", { name: /Original instruction/ }));
  expect(await screen.findByText("Ledger", { selector: "blockquote" })).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperObjectiveInputs")).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Next page" }));
  expect(await screen.findByText("Deliver", { selector: "blockquote" })).toBeTruthy();
  expect(bridge.request).toHaveBeenCalledWith("listHyperContextInputPassages", expect.objectContaining({
    path: { objective_id: "harbor", receipt_id: "receipt", input_id: "original" },
    query: expect.objectContaining({ cursor: "second-passage" }),
  }));
  fireEvent.click(screen.getByRole("button", { name: "View complete instruction" }));
  expect(await screen.findByText("Ledger with unrelated archived notes. Deliver")).toBeTruthy();
  const page = context.api.key("listHyperContextInputPassages", {
    path: { objective_id: "harbor", receipt_id: "receipt", input_id: "original" },
    query: { limit: 50, cursor: "second-passage" },
  });
  expect(context.api.snapshot(page).data).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: /Original instruction/ }));
  await waitFor(() => expect(context.api.snapshot(page).data).toBeUndefined());
});

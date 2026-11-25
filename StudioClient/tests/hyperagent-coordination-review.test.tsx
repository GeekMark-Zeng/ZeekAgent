// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../src/features/hyperagent/HyperAgentPage";
import { DeliveryReceipt } from "../src/features/hyperagent/DeliveryReceipt";
import { AcceptanceReport } from "../src/features/hyperagent/AcceptanceReport";
import { LastJointCheck } from "../src/features/hyperagent/LastJointCheck";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), saveVerificationMarkdown: vi.fn(), downloadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
const reply = (data: unknown) => ({ status: 200, headers: {}, data });
afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); vi.restoreAllMocks(); vi.resetAllMocks(); });

const targets = ["API", "Web"].map((workspace, i) => ({
  id: "target-" + i, objective_id: "g", work_item_id: "task-" + i, state: "registered",
  input_revision: 1, instruction_received: true, outcome: i ? "Check the ledger page" : "Check the ledger service",
  workspace: { id: workspace, name: workspace, root_path: "C:/" + workspace },
}));
const criterion = "Reopen the same saved record.";
const pending = {
  id: "notice", objective_id: "g", subject_id: "approval", state: "pending", purpose: "approval",
  semantic_revision: 1, read_revision: 1, published_at: "2026-11-23T01:05:00Z",
  source: { id: "approval", kind: "approval", label: "Start ledger service", workspace_id: "Web",
    workspace_name: "Web", session_id: "session-web", run_id: "run", generation: 1, version: 2 },
};
function openConsole() {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "epoch"]), "g");
  const context = clientContext();
  const plan = { status: "proposed", summary: "Assign local work", job_id: "job", input_revision: 1 };
  bridge.request.mockImplementation(async (op, args) => {
    if (op === "getHyperAgent") return reply({ enabled: true, database_epoch: "epoch" });
    if (op === "getHyperObjective") return reply({ id: "g", title: "Ledger", intent: "active",
      input_revision: 1, requirements_revision: 1, work_item_count: 2, planning: plan });
    if (op === "listHyperObjectiveInputs") return reply({ items: [{ id: "input", text: "Test the ledger",
      input_revision: 1, delivery_state: "proposed", planning: plan }] });
    if (op === "listHyperTargetResolutions") return reply({ items: targets });
    if (op === "listHyperRequirements") return reply({ items: [{
      id: "r", text: criterion, source_input_id: "input", input_revision: 1, state: "joint_evidence_required",
      owner_task_id: "task-1", participants: [{ task_id: "task-1", workspace_name: "Web" }],
    }] });
    if (op === "listHyperNotifications" && args.query?.objective_id === "g" && args.query?.pending_only) {
      return reply({ items: [pending] });
    }
    if (op === "getHyperTask") return reply({ id: "task-1", objective_id: "g", workspace_id: "Web",
      workspace_name: "Web", session_id: "session-web", outcome: targets[1].outcome, dependency_count: 1 });
    if (op === "listHyperTaskInstructions") return reply({ items: [{ id: "i", text: "Check the original record ID.",
      message_id: "m1", message_version: 1, message_digest: "digest", delivered_at: "2026-11-23T01:05:00Z" }] });
    if (op === "listHyperTaskDependencies") return reply({ items: [{ id: "edge", required_result: "ledger.py v3",
      upstream_outcome: "Check the ledger service", state: "available" }] });
    return reply({ items: [] });
  });
  render(<PreferencesProvider><ClientTestContext value={context}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  return context;
}

it("shows accepted assignments and opens the recipient's instruction and dependencies in the inspector", async () => {
  const client = openConsole();
  expect(await screen.findByText("Assigned to API and Web")).toBeTruthy();
  expect(screen.queryByText("Assign local work")).toBeNull();
  const checklist = await screen.findByRole("button", { name: "Delivery checklist" });
  expect(checklist.getAttribute("aria-expanded")).toBe("true");
  expect(await screen.findByText("Joint verification needed")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /Check the ledger page/ }));
  const detail = await screen.findByRole("region", { name: "Work item details" });
  expect(await within(detail).findByText("Check the original record ID.")).toBeTruthy();
  expect(await within(detail).findByText("ledger.py v3")).toBeTruthy();
  fireEvent.click(within(detail).getByRole("button", { name: "Open workspace conversation" }));
  expect(client.selectWorkspace).toHaveBeenCalledWith("Web");
  expect(client.selectSession).toHaveBeenCalledWith("session-web");
  fireEvent.click(within(detail).getByRole("button", { name: "Back to requirements" }));
  const overview = (await screen.findByRole("button", { name: "Delivery checklist" })).closest("section")!;
  expect(await within(overview).findByText(criterion)).toBeTruthy();
});

it("surfaces an already read pending decision above the requirements and opens the native approval", async () => {
  const client = openConsole();
  const actions = await screen.findByRole("region", { name: "Needs your attention" });
  const checklist = screen.getByRole("button", { name: "Delivery checklist" });
  expect(actions.compareDocumentPosition(checklist) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  fireEvent.click(within(actions).getByRole("button", { name: /Start ledger service/ }));
  expect(client.selectSession).toHaveBeenCalledWith("session-web", {
    kind: "approval", id: "approval", version: 2, runId: "run", generation: 1,
  });
});

it("shows the recorded failing browser step before opening that run's original screenshots", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  bridge.request.mockResolvedValue(reply({ id: "web", objective_id: "g", run_id: "run", workspace_id: "w",
    session_id: "s", workspace_name: "Web", execution: { generation: 2 } }));
  render(<PreferencesProvider><ClientTestContext value={context}><LastJointCheck goal="g" item={{ owner_task_id: "web",
    last_joint_attempt: { process_id: "p", report_artifact_id: "raw", run_id: "run", generation: 2,
      source: { path: "ledger.py", publication_version: 3 }, check: { requirement: criterion, status: "failed",
        browser_step: 4, value_confirmed: true, resource_confirmed: false,
        write: { method: "POST", status: 201 }, read: { method: "GET", status: 200 } } },
  }} /></ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button", { name: "View failed step" }));
  const reader = await screen.findByRole("dialog", { name: "Acceptance report" });
  expect(await within(reader).findByText("Browser step 5")).toBeTruthy();
  expect(within(reader).getByText("The read could not be matched to the saved record.")).toBeTruthy();
  fireEvent.click(within(reader).getByRole("button", { name: "View verification screenshots" }));
  expect(context.selectSession).toHaveBeenCalledWith("s", {
    kind: "browser_report", id: "p", reportId: "raw", runId: "run", generation: 2,
  });
});

it("refuses to export a progress report assembled across a requirements change", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async op => op === "listHyperRequirements" ? reply({ items: [
    { id: "old", text: criterion, state: "awaiting_evidence", participants: [] },
  ] }) : reply({ id: "g", version: 3, requirements_revision: 2 }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}><AcceptanceReport source={{
    kind: "progress", goal: "g", objective: { id: "g", version: 2, input_revision: 1, requirements_revision: 1 },
  }} /></ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button", { name: "View progress report" }));
  expect((await screen.findByRole("alert")).textContent).toContain("The requirements changed");
  expect((screen.getByRole("button", { name: "Download Markdown" }) as HTMLButtonElement).disabled).toBe(true);
  expect(bridge.saveVerificationMarkdown).not.toHaveBeenCalled();
});

it("keeps a previous delivery with its original input and downloads that revision's report", async () => {
  const goal = { id: "history", title: "Ledger history", input_revision: 2, intent: "active" };
  const completed = (revision: number) => ({
    id: "notice-" + revision, input_revision: revision, requirements_revision: revision,
    outcome_count: 3, published_at: "2026-11-21T00:00:00Z",
    joint_reports: [{ task_id: "web", process_id: "process-" + revision, artifact_id: "report-" + revision }],
  });
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return reply({ database_epoch: "delivery" });
    if (op === "listHyperObjectives") return reply({ items: [goal] });
    if (op === "getHyperObjective") return reply({ ...goal, closure: "completed", completion: completed(2) });
    if (op === "listHyperObjectiveInputs") return reply({ items: [2, 1].map((revision) => ({
      id: "input-" + revision, text: "Ledger request " + revision, input_revision: revision,
      delivery_state: "proposed", completions: [completed(revision)],
    })) });
    return reply({ items: [] });
  });
  bridge.downloadFile.mockResolvedValue(undefined);
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByText(goal.title));
  const previous = (await screen.findByText("Previously delivered")).closest("article")!;
  expect(previous.textContent).toContain("Ledger request 1");
  const delivery = within(previous).getByText("Previously delivered").closest("section")!;
  expect(delivery.querySelector("footer time")?.getAttribute("datetime")).toBe(completed(1).published_at);
  expect((await screen.findByText("Ledger request 2")).closest("article")?.textContent).toContain("Objective delivered");
  fireEvent.click(within(delivery).getByText("Technical details"));
  fireEvent.click(within(delivery).getByRole("button", { name: "Download original JSON" }));
  expect(bridge.downloadFile).toHaveBeenCalledWith("report-1", "verification-process-1.json");
});

it("previews and saves every page of the historical delivery as the same Markdown document", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const original = 'Save the record to "C:/' + "long-project-name/".repeat(4) + 'service/ledger.json".';
  bridge.request.mockImplementation(async (op, args) => {
    if (op !== "listHyperDeliveryOutcomes") return reply({ items: [] });
    expect(args.path).toEqual({ objective_id: "g", delivery_id: "older" });
    return reply(args.query.cursor ? { items: [{ id: "b", requirement: "Reopen the **same** record",
      state: "evidence_stale" }] } : { items: [{ id: "a", requirement: original, state: "local_verified",
      check: "browser", verification_summary: "Stored record 51", reply: { workspace_name: "Web", version: 3 } }],
      next_cursor: "more" });
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <DeliveryReceipt goal="g" current={false} receipt={{ id: "older", input_revision: 2, requirements_revision: 3,
      outcome_count: 2, published_at: "2026-11-23T01:05:00Z" }} />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button", { name: "View acceptance report" }));
  const dialog = await screen.findByRole("dialog", { name: "Acceptance report" });
  expect(await within(dialog).findByText("Stored record 51")).toBeTruthy();
  const result = within(dialog).getByRole("row", { name: /Reopen the \*\*same\*\* record/ });
  expect(within(result).getByText("Evidence needs rechecking")).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: "Download Markdown" }));
  await waitFor(() => expect(bridge.saveVerificationMarkdown).toHaveBeenCalledOnce());
  const [markdown] = bridge.saveVerificationMarkdown.mock.calls[0];
  expect(markdown).toContain("# Acceptance report");
  expect(markdown).toContain("Stored record 51");
  expect(markdown).toContain("Evidence needs rechecking");
  expect(markdown).toContain("2026-11-23T01:05:00Z");
  expect(markdown).toContain(original);
  fireEvent.click(within(dialog).getByRole("button", { name: "Close dialog" }));
  fireEvent.click(screen.getByRole("button", { name: "2 verified outcomes" }));
  expect(await screen.findByText('Save the record to "…/service/ledger.json".')).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Show full paths" }));
  expect(screen.getByText(original)).toBeTruthy();
});

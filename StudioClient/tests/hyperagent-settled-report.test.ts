import { expect, it, vi } from "vitest";
import { acceptanceMarkdown } from "../src/features/hyperagent/acceptance-markdown";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);

const digest = "sha256:original";
const objective = { id: "audit", version: 4, input_revision: 1, requirements_revision: 3,
  synthesis: { status: "blocked", reason: "workspace_acceptance_incomplete", assessment_digest: digest,
    requirements: ["Publish a release decision."] } };
const owner = { task_id: "work", workspace_id: "space", workspace_name: "Delta" };
const delivery = { message_id: "answer", message_version: 2, message_digest: "hash", verification_status: "incomplete" };
const task = { id: "work", objective_id: "audit", workspace_id: "space", session_id: "session", run_id: "run",
  execution: { generation: 1, run_status: "succeeded", verification_snapshot_id: "snapshot", delivery,
    checks: [{ name: "acceptance", required: true, status: "blocked" }] } };
const title = "Verify the actual CLI.";
const reason = "No current evidence for reopening the saved journal.";
const observed = "The command was run. Persistence across reopen remains unverified.";
const phase = { generation: 1, phase: "verify", status: "failed", details: { snapshot: { snapshot_id: "snapshot" },
  reports: { acceptance: { required: true, stale: false, report: { status: "blocked", summary: reason,
    findings: [reason], acceptance_items: [{ requirement: title, status: "blocked", evidence: reason }] } } } } };
const evidence = { id: "result", kind: "result", version: 1, digest, ...owner, session_id: "session",
  run_id: "run", generation: 1, summary: observed, created_at: "2026-12-04T02:00:00Z" };

it.each(["complete", "foreign", "changed"])("binds an unsuccessful report to the settled plan (%s)", async fault => {
  bridge.request.mockImplementation(async (op, options) => {
    let data: unknown;
    if (op === "getHyperObjective") data = fault === "changed" ? { ...objective,
      synthesis: { ...objective.synthesis, assessment_digest: "sha256:later" } } : objective;
    else if (op === "listHyperRequirements") data = { items: [{ state: "awaiting_evidence", text: title,
      participants: [owner], owner_task_id: "work" }] };
    else if (op === "listHyperTargetResolutions") data = { items: [{ state: "registered", objective_id: "audit",
      input_revision: 1, work_item_id: "work", workspace: { id: "space", name: "Delta", root_path: "C:/ZeekTest/Delta" } }] };
    else if (op === "getHyperTask") data = task;
    else if (op === "listHyperTaskReports") data = { items: [evidence] };
    else if (op === "getRun") data = { id: "run", status: "succeeded", generation: 1,
      session_id: fault === "foreign" ? "other" : "session", execution_limit: { work_item_id: "work" },
      phases: [phase, { generation: 1, phase: "response", status: "completed", details: { delivery: {
        final_message_id: "answer", final_message_version: 2, final_message_digest: "hash",
        verification_status: "incomplete", files: [{ path: "journal.py", kind: "add" }] } } }] };
    else if (op === "listRunProcesses") {
      expect(options.path.run_id).toBe("run");
      data = { items: [{ id: "process-one", run_id: "run", generation: 1, status: "exited",
        exit_code: 0, termination_reason: "completed" }] };
    } else throw Error("Unexpected operation " + op);
    return { data, status: 200, headers: {} };
  });
  const rendered = acceptanceMarkdown({ kind: "progress", goal: "audit", objective }, s => s, new AbortController().signal);
  if (fault !== "complete") { await expect(rendered).rejects.toThrow(); return; }
  const result = await rendered;
  expect(result).toContain("# Acceptance report");
  expect(result).toContain("Delivery did not pass acceptance");
  expect(result).toContain("0 of 2 requirements");
  expect(result).toContain("C:/ZeekTest/Delta");
  expect(result).toContain("journal.py");
  expect(result).toContain(reason);
  expect(result).toContain(observed);
  expect(result).toContain("1/1");
  expect(result).toContain(digest);
  expect(result).not.toContain("Objective delivered");
});

it("includes the signed workspaces' file locations and process results in a current verified report", async () => {
  const decision = { status: "verified", requirements: ["List deliverables and test results."], summary: "Ready.",
    citations: [{ source: evidence, quote: observed, claim_numbers: [1] }] };
  const receipt = { id: "signed", input_revision: 1, requirements_revision: 2, outcome_count: 1, synthesis: decision };
  let fetchedNative = false;
  bridge.request.mockImplementation(async (op, options) => {
    let data: unknown;
    if (op === "listHyperDeliveryOutcomes") data = { items: [{ state: "coordinator_verified", requirement: "Decide.",
      synthesis: decision }] };
    else if (op === "getHyperObjective") data = { id: "audit", closure: "completed", completion: receipt };
    else if (op === "listHyperTargetResolutions") data = { items: [{ state: "registered", objective_id: "audit",
      input_revision: 1, work_item_id: "work", workspace: { id: "space", name: "Delta", root_path: "C:/ZeekTest/Delta" } }] };
    else if (op === "getHyperTask") data = { ...task, execution: { ...task.execution,
      delivery: { ...delivery, verification_status: "completed" }, checks: [{ name: "acceptance", required: true,
        status: "passed" }] } };
    else if (op === "listHyperTaskReports") {
      expect(options.query.report_id).toBe("result");
      data = { items: [evidence] };
    } else if (op === "getRun") {
      fetchedNative = true;
      data = { id: "run", status: "succeeded", generation: 1, session_id: "session", execution_limit: { work_item_id: "work" },
        phases: [{ generation: 1, phase: "response", status: "completed", details: { delivery: {
          final_message_id: "answer", final_message_version: 2, final_message_digest: "hash",
          verification_status: "completed", files: [{ path: "journal.py" }] } } }] };
    } else if (op === "listRunProcesses") data = { items: [{ run_id: "run", generation: 1, status: "exited",
      exit_code: 0, termination_reason: "completed" }] };
    else throw Error("Unexpected operation " + op);
    return { data, status: 200, headers: {} };
  });
  const report = await acceptanceMarkdown({ kind: "delivery", goal: "audit", receipt, current: true },
    s => s, new AbortController().signal);
  expect(report).toContain("Objective delivered");
  expect(report).toContain("C:/ZeekTest/Delta");
  expect(report).toContain("journal.py");
  expect(report).toContain("1/1");
  expect(fetchedNative).toBe(true);
});

it.each(["same turn", "another turn"])("binds earlier file changes to the retry chain (%s)", async ownership => {
  const scope = { work_item_id: "work" };
  const activeRun = { id: "run", status: "succeeded", generation: 1, session_id: "session", turn_id: "turn",
    execution_limit: scope, retry_of_run_id: "first",
    phases: [phase, { generation: 1, phase: "response", status: "completed", details: { delivery: {
      final_message_id: "answer", final_message_version: 2, final_message_digest: "hash",
      verification_status: "incomplete", files: [{ path: "test_journal.py" }] } } }] };
  const earlierRun = { ...activeRun, id: "first", turn_id: ownership === "same turn" ? "turn" : "foreign",
    retry_of_run_id: null, phases: [{ generation: 1, phase: "response",
    status: "completed", details: { delivery: { final_message_id: "initial-answer", files: [{ path: "journal.py" },
      { path: "test_journal.py" }], verification_status: "incomplete" } } }] };
  bridge.request.mockImplementation(async (op, options) => {
    let data: unknown;
    if (op === "getHyperObjective") data = objective;
    else if (op === "listHyperRequirements") data = { items: [] };
    else if (op === "listHyperTargetResolutions") data = { items: [{ state: "registered", objective_id: "audit",
      input_revision: 1, work_item_id: "work", workspace: { id: "space", name: "Delta", root_path: "C:/ZeekTest/Delta" } }] };
    else if (op === "getHyperTask") data = task;
    else if (op === "getRun") data = options.path.run_id === "first" ? earlierRun : activeRun;
    else if (op === "listHyperTaskReports") data = { items: [evidence] };
    else if (op === "listRunProcesses") {
      expect(options.path.run_id).toBe("run");
      data = { items: [] };
    } else throw Error("Unexpected operation " + op);
    return { data, status: 200, headers: {} };
  });
  const rendered = acceptanceMarkdown({ kind: "progress", goal: "audit", objective },
    s => s, new AbortController().signal);
  if (ownership === "another turn") {
    await expect(rendered).rejects.toThrow("The requirements changed.");
    return;
  }
  const markdown = await rendered;
  expect(markdown).toContain("Earlier recorded changes in this turn\n\n- journal.py");
  expect(markdown.match(/- test\\_journal\.py/g)).toHaveLength(1);
  expect(markdown).toContain("Successful processes / attempts for this run · 0/0");
});

import type { Request } from "../../client-sdk/transport";
import { number, record, records, text, type RecordValue } from "../records";
import { latestWorkspaceResult } from "./delivery-answers";
import { plain, quoteAnswer } from "./report-markdown-text";

type Translate = (key: string) => string;
const changed = "The requirements changed. Reopen the report.";

export function assessmentDigest(objective: RecordValue): string {
  const decision = record(objective.synthesis);
  return decision.status === "blocked" && decision.reason === "workspace_acceptance_incomplete"
    ? text(decision.assessment_digest) : "";
}

async function collectPages(read: (cursor: string) => Promise<RecordValue>) {
  const rows: RecordValue[] = [], cursors = new Set<string>();
  let cursor = "";
  do {
    const page = await read(cursor);
    if (!Array.isArray(page.items)) throw Error("The report data is unavailable.");
    rows.push(...records(page.items));
    cursor = text(page.next_cursor);
    if (cursor && cursors.has(cursor)) throw Error(changed);
    cursors.add(cursor);
  } while (cursor);
  return rows;
}

function responsePhase(run: RecordValue) {
  return records(run.phases).filter(phase => phase.generation === run.generation && phase.phase === "response").at(-1);
}

function recordedPaths(delivery: RecordValue) {
  return records(delivery.files).map(file => text(file.path)).filter(Boolean);
}

async function earlierFiles(request: Request, run: RecordValue, task: RecordValue, files: string[], signal: AbortSignal) {
  const seenRuns = new Set([text(run.id)]);
  const seenPaths = new Set(files);
  const paths: string[] = [];
  let preceding = text(run.retry_of_run_id);
  while (preceding) {
    if (seenRuns.has(preceding)) throw Error(changed);
    seenRuns.add(preceding);
    let earlier: RecordValue;
    try {
      earlier = record((await request("getRun", { path: { run_id: preceding }, signal })).data);
    } catch (error) {
      if (record(error).code === "resource_not_found") break;
      throw error;
    }
    if (earlier.id !== preceding || !run.turn_id || earlier.turn_id !== run.turn_id ||
        earlier.session_id !== run.session_id || earlier.development_id !== run.development_id ||
        record(earlier.execution_limit).work_item_id !== task.id ||
        !["succeeded", "failed", "cancelled"].includes(text(earlier.status))) throw Error(changed);
    const phase = responsePhase(earlier), delivery = record(record(phase?.details).delivery);
    if (phase?.status === "completed" && delivery.final_message_id) {
      for (const file of recordedPaths(delivery)) {
        if (seenPaths.has(file)) continue;
        seenPaths.add(file);
        paths.push(file);
      }
    }
    preceding = text(earlier.retry_of_run_id);
  }
  return paths;
}

async function workspaceSection(request: Request, goal: string, target: RecordValue, t: Translate, signal: AbortSignal, pin?: RecordValue) {
  const workspace = record(target.workspace), taskId = text(target.work_item_id);
  const task = record((await request("getHyperTask", {
    path: { task_id: taskId }, query: { objective_id: goal }, signal,
  })).data);
  const execution = record(task.execution), generation = number(execution.generation), runId = text(task.run_id);
  if (!generation || !runId || !task.session_id || task.id !== taskId ||
      task.objective_id !== goal || task.workspace_id !== workspace.id) throw Error(changed);
  if (pin && (pin.task_id !== task.id || pin.workspace_id !== workspace.id || pin.run_id !== runId ||
      pin.session_id !== task.session_id || pin.generation !== generation ||
      record(execution.delivery).verification_status !== "completed")) throw Error(changed);
  const path = { run_id: runId };
  const run = record((await request("getRun", { path, signal })).data);
  if (run.id !== runId || run.session_id !== task.session_id || run.generation !== generation ||
      run.status !== execution.run_status || record(run.execution_limit).work_item_id !== taskId ||
      !["succeeded", "failed", "cancelled"].includes(text(run.status))) throw Error(changed);
  const response = responsePhase(run);
  const native = record(record(response?.details).delivery), receipt = record(execution.delivery);
  const lines = ["", "### " + plain(workspace.name || task.workspace_name), "", plain(workspace.root_path)];
  let files: string[] = [];
  if (receipt.message_id) {
    if (response?.status !== "completed" || native.final_message_id !== receipt.message_id ||
        native.verification_status !== receipt.verification_status ||
        (native.final_message_version != null && native.final_message_version !== receipt.message_version) ||
        (native.final_message_digest != null && native.final_message_digest !== receipt.message_digest) ||
        !Array.isArray(native.files)) throw Error(changed);
    files = recordedPaths(native);
    lines.push("", t("Recorded file changes"), "", ...(files.length ? files.map(f => "- " + plain(f))
      : [t("No recorded file changes")]));
  } else {
    lines.push("", t("No confirmed delivery receipt"));
  }
  let snapshot = "";
  const [report, processes, prior] = await Promise.all([
    latestWorkspaceResult(request, goal, task, signal, pin),
    collectPages(async cursor => {
      const result = record((await request("listRunProcesses", {
        path, query: { limit: 100, ...(cursor && { cursor }), ...(snapshot && { snapshot_cursor: snapshot }) }, signal,
      })).data);
      if (snapshot && result.snapshot_cursor !== snapshot) throw Error(changed);
      snapshot = text(result.snapshot_cursor);
      return result;
    }),
    earlierFiles(request, run, task, files, signal),
  ]);
  if (pin && !report) throw Error(changed);
  if (prior.length) lines.push("", t("Earlier recorded changes in this turn"), "", ...prior.map(file => "- " + plain(file)));
  const attempts = processes.filter(p => p.run_id === runId && p.generation === generation);
  const passed = attempts.filter(p => p.status === "exited" && p.exit_code === 0 && p.termination_reason === "completed");
  const phases = records(run.phases).filter(p => p.generation === generation);
  const review = record(phases.filter(p => p.phase === "verify").at(-1)?.details);
  const pinned = !!execution.verification_snapshot_id &&
    record(review.snapshot).snapshot_id === execution.verification_snapshot_id;
  const checks = records(execution.checks).filter(c => c.required);
  lines.push("", t("Formal verification"), "");
  if (!checks.length) lines.push(t("No recorded required check"));
  for (const check of checks) {
    lines.push("- " + plain(check.name) + " · " + t(checkState(text(check.status))));
    const entry = record(record(review.reports)[text(check.name)]), verdict = record(entry.report);
    if (!pinned || entry.stale || check.status !== verdict.status) continue;
    if (verdict.summary) lines.push("", quoteAnswer(text(verdict.summary)));
    const findings = new Set(Array.isArray(verdict.findings) ? verdict.findings.map(v => text(v)).filter(Boolean) : []);
    findings.delete(text(verdict.summary));
    for (const item of records(verdict.acceptance_items)) {
      if (["failed", "blocked"].includes(text(item.status)) && item.evidence && item.evidence !== verdict.summary)
        findings.add(text(item.requirement) + " · " + text(item.evidence));
    }
    for (const finding of findings) lines.push("", quoteAnswer(finding));
  }
  lines.push("", t("Successful processes / attempts for this run") + " · " + passed.length + "/" + attempts.length);
  if (report) lines.push("", t("Workspace-reported result"), "", quoteAnswer(text(report.summary)), "",
    plain(report.id) + " · v" + number(report.version) + " · " + plain(report.digest));
  else lines.push("", t("No workspace result was published."));
  lines.push("", t("Verification evidence") + " · " + plain(runId) + " · " + t("Generation") + " " + generation);
  if (pinned) lines.push("", t("Verification snapshot") + " · " + plain(execution.verification_snapshot_id));
  return lines;
}

function checkState(status: string) {
  const labels: Record<string, string> = { passed: "Passed", failed: "Failed", blocked: "Blocked",
    skipped: "Skipped", stale: "Evidence needs rechecking", missing: "No recorded required check" };
  return labels[status] || "Source unavailable";
}

export async function settledReportSections(request: Request, goal: string, revision: number, t: Translate, signal: AbortSignal,
  pins?: Map<string, RecordValue>) {
  const allTargets = await collectPages(async cursor => record((await request("listHyperTargetResolutions", {
    path: { objective_id: goal }, query: { input_revision: revision, limit: 100, ...(cursor && { cursor }) }, signal,
  })).data));
  const targets = pins ? allTargets.filter(row => pins.has(text(row.work_item_id))) : allTargets;
  const seen = new Set<string>();
  for (const target of targets) {
    const id = text(target.work_item_id);
    if (target.objective_id !== goal || target.input_revision !== revision || target.state !== "registered" ||
        !record(target.workspace).id || !id || seen.has(id)) throw Error(changed);
    seen.add(id);
  }
  if (!targets.length || (pins && seen.size !== pins.size)) throw Error(changed);
  const lines = ["", "## " + t("Workspace results")];
  for (let i = 0; i < targets.length; i += 4) {
    signal.throwIfAborted();
    const group = await Promise.all(targets.slice(i, i + 4).map(target =>
      workspaceSection(request, goal, target, t, signal, pins?.get(text(target.work_item_id)))));
    for (const section of group) lines.push(...section);
  }
  return lines;
}

import type { Request } from "../../client-sdk/transport";
import { number, record, records, text, type RecordValue } from "../records";
import { compactRequirement } from "./requirement-text";
import { pendingWorkspaceResults, readWorkspaceAnswers } from "./delivery-answers";
import { peerEvidence } from "./workspace-evidence";
import { synthesisLabel, synthesisRequirements, synthesisSources } from "./synthesis-status";
import { escapedLine, plain, quoteAnswer } from "./report-markdown-text";
import { assessmentDigest, settledReportSections } from "./settled-workspace-report";

export const requirementLabels: Record<string, string> = {
  unassigned: "No acceptance owner", awaiting_workspace: "Workspace selection pending",
  awaiting_evidence: "Awaiting verification evidence", joint_evidence_required: "Joint verification needed",
  local_verified: "Local verification passed", joint_verified: "Joint verification passed",
  coordinator_verified: "Coordinator verification passed",
  evidence_stale: "Evidence needs rechecking", review_required: "Recovery review required",
  optional_not_delivered: "Not delivered", replaced: "Replaced",
  unaccepted: "No accepted evidence for this requirement",
};

export type ReportSource =
  | { kind: "delivery"; goal: string; receipt: RecordValue; current: boolean }
  | { kind: "progress"; goal: string; objective: RecordValue }
  | { kind: "joint"; task: RecordValue; attempt: RecordValue };

type Translate = (key: string) => string;

export function reportIsProgress(source: ReportSource) {
  return source.kind === "progress" && !assessmentDigest(source.objective);
}

export function jointResult(check: RecordValue, t: Translate) {
  for (const label of ["write", "read"]) {
    const exchange = record(check[label]);
    if (number(exchange.status) >= 400) return t("{method} returned HTTP {status}.")
      .replace("{method}", text(exchange.method)).replace("{status}", String(exchange.status));
  }
  if (check.resource_confirmed === false && check.value_confirmed === true)
    return t("The read could not be matched to the saved record.");
  if (check.value_confirmed === false)
    return t("The saved value was not confirmed by the service response.");
  return t(check.status === "passed" ? "Joint verification passed" : "Joint verification failed");
}

function jointFacts(attempt: RecordValue, t: Translate) {
  const check = record(attempt.check), file = record(attempt.source);
  const lines = [jointResult(check, t)];
  if (typeof check.browser_step === "number")
    lines.push(t("Browser step {step}").replace("{step}", String(check.browser_step + 1)));
  for (const [label, value] of [["Write", check.write], ["Read", check.read]] as const) {
    const exchange = record(value);
    if (exchange.method) lines.push(t(label) + " · " + plain(exchange.method) + " " + number(exchange.status));
  }
  for (const version of [file, ...records(file.upstream)]) {
    if (version.path) lines.push(plain(version.path) + " · v" + number(version.publication_version));
  }
  return lines;
}

async function readRows(request: Request, source: Exclude<ReportSource, { kind: "joint" }>, signal: AbortSignal) {
  const delivery = source.kind === "delivery";
  const path = { objective_id: source.goal };
  const rows: RecordValue[] = [], cursors = new Set<string>();
  let cursor = "";
  do {
    const query = { limit: 100, ...(cursor && { cursor }) };
    const response = delivery
      ? await request("listHyperDeliveryOutcomes", {
        path: { ...path, delivery_id: text(source.receipt.id) }, query, signal,
      })
      : await request("listHyperRequirements", { path, query, signal });
    const data = record(response.data);
    if (!Array.isArray(data.items)) throw Error("The report data is unavailable.");
    rows.push(...records(data.items));
    cursor = text(data.next_cursor);
    if (cursor && cursors.has(cursor)) throw Error("The report pages changed. Reopen the report.");
    if (cursor) cursors.add(cursor);
  } while (cursor);
  if (source.kind === "delivery" && typeof source.receipt.outcome_count === "number" &&
      rows.length !== source.receipt.outcome_count + number(source.receipt.unverified_optional_count))
    throw Error("The report data is unavailable.");
  return rows;
}

export async function acceptanceMarkdown(request: Request, source: ReportSource, t: Translate, signal: AbortSignal) {
  const lines = ["# " + t(reportIsProgress(source) ? "Progress report" : "Acceptance report"), ""];
  if (source.kind === "joint") {
    const check = record(source.attempt.check);
    lines.push("## " + plain(check.requirement), "", plain(source.task.workspace_name),
      "", ...jointFacts(source.attempt, t).map(line => "- " + line),
      "", t("Verification evidence") + " · " + plain(source.attempt.report_artifact_id));
    return lines.join("\n") + "\n";
  }
  const rows = await readRows(request, source, signal);
  const published = source.kind === "delivery";
  const assessment = source.kind === "progress" ? assessmentDigest(source.objective) : "";
  const pins = new Map<string, RecordValue>();
  if (published && source.current && record(source.receipt.synthesis).status === "verified") {
    for (const { source: ref } of synthesisSources(record(source.receipt.synthesis))) {
      if (ref.kind === "result" && ref.task_id && ref.id && ref.digest) pins.set(text(ref.task_id), ref);
    }
  }
  const answers = await readWorkspaceAnswers(request, source.goal, rows, published, signal);
  const pending = reportIsProgress(source) ? await pendingWorkspaceResults(request, source.goal, rows, signal) : [];
  const sections = assessment && source.kind === "progress"
    ? await settledReportSections(request, source.goal, number(source.objective.input_revision), t, signal)
    : published && pins.size ? await settledReportSections(request, source.goal, number(source.receipt.input_revision), t, signal, pins) : [];
  if (source.kind === "progress") {
    const response = await request("getHyperObjective", {
      path: { objective_id: source.goal }, query: { plan_view: "summary" }, signal,
    });
    const latest = record(response.data);
    if (latest.id !== source.goal || latest.version !== source.objective.version ||
        latest.requirements_revision !== source.objective.requirements_revision || assessmentDigest(latest) !== assessment)
      throw Error("The requirements changed. Reopen the report.");
    const decision = record(latest.synthesis);
    if (decision.status) rows.push({ text: synthesisRequirements(decision), synthesis: decision });
  } else if (pins.size) {
    const latest = record((await request("getHyperObjective", { path: { objective_id: source.goal },
      query: { plan_view: "summary" }, signal })).data);
    if (latest.id !== source.goal || latest.closure !== "completed" || record(latest.completion).id !== source.receipt.id)
      throw Error("The requirements changed. Reopen the report.");
  }
  const info = published ? source.receipt : source.objective;
  const observed = rows.filter(item => ["joint_verified", "local_verified", "coordinator_verified"]
    .includes(text(item.state))).length;
  const verdict = assessment ? t("Delivery did not pass acceptance") :
    published ? t(source.current ? "Objective delivered" : "Previously delivered") : plain(info.title);
  lines.push("**" + verdict + "** · " + t("{verified} of {total} requirements have current evidence")
    .replace("{verified}", String(observed)).replace("{total}", String(rows.length)));
  if (published) {
    lines.push("", t("Published at") + " · " + plain(info.published_at));
  } else {
    lines.push("", t("Captured at") + " · " + new Date().toISOString());
  }
  if (assessment) {
    lines.push("", "## " + t("Coordinator decision"), "",
      t("Workspace execution has finished. Required evidence is incomplete, so this delivery is not accepted."),
      "", t("Assessment reference") + " · " + plain(assessment), ...sections);
  }
  const signed = record(rows.find(row => row.state === "coordinator_verified")?.synthesis);
  if (signed.status === "verified") {
    const sources = synthesisSources(signed);
    function cite(statement: unknown, claim: number) {
      const numbers = sources.flatMap((group, i) => group.claims.has(claim) ? [i + 1] : []);
      return plain(statement) + (numbers.length ? " [" + numbers.join(", ") + "]" : "");
    }
    lines.push("", "## " + t("Coordinator decision"), "", cite(signed.summary, 1));
    for (const [i, step] of (Array.isArray(signed.next_steps) ? signed.next_steps : []).entries())
      lines.push("- " + cite(step, i + 2));
    for (const [index, { source: ref, passages }] of sources.entries()) {
      lines.push("", "### " + (index + 1) + ". " + plain(ref.workspace_name) + " · v" + number(ref.version),
        "", ...passages.map(passage => "> " + plain(passage)), "", plain(ref.id) + " · " + plain(ref.digest));
    }
    if (published && sections.length) lines.push(...sections);
  }
  const entries = rows.map(item => {
    const state = text(item.state), evidence = record(item.evidence), reply = record(item.reply);
    const participants = records(item.participants);
    const owner = participants.find(person => person.task_id && person.task_id === item.owner_task_id);
    const peers = peerEvidence(item);
    const workspace = item.separate_acceptance === true && participants.length
      ? participants.map(person => plain(person.workspace_name)).filter(Boolean).join(" / ")
      : [reply.workspace_name || owner?.workspace_name, ...peers.map(peer => peer.workspace_name)]
        .map(plain).filter(Boolean).join(" / ");
    const label = t(item.synthesis ? synthesisLabel(record(item.synthesis)) :
      assessment && state === "awaiting_evidence" ? "No accepted evidence for this requirement" :
      requirementLabels[state] || "Source unavailable");
    const original = text(item.requirement || item.text);
    return { item, evidence, reply, peers, original, name: plain(compactRequirement(original)) || t("Source unavailable"),
      workspace: item.synthesis || text(item.id).endsWith(":synthesis") ? "HyperAgent" : workspace,
      label: item.required === false ? t("Optional · {status}").replace("{status}", label) : label };
  });
  for (let start = 0; start < entries.length; start += 40) {
    const batch = entries.slice(start, start + 40);
    const range = entries.length > 40 ? ` · ${start + 1}–${start + batch.length}` : "";
    lines.push("", "## " + t("Delivery checklist") + range,
      "", "| " + [t("Requirement"), t("Acceptance owner"), t("Result")].join(" | ") + " |", "| --- | --- | --- |");
    for (const entry of batch) lines.push("| " + [entry.name, entry.workspace || "—", entry.label].join(" | ") + " |");
  }
  const references: string[][] = [];
  for (const [i, { item, evidence, reply, peers, name, original, label }] of entries.entries()) {
    lines.push("", "## " + (i + 1) + ". " + name, "", label);
    if (item.verification_summary) lines.push("", item.source_citations_verified === true
      ? text(item.verification_summary).split("\n").map(escapedLine).join("\n") : plain(item.verification_summary));
    if (item.check || evidence.check)
      lines.push("", t("Verification check") + " · " + plain(item.check || evidence.check));
    if (item.joint_check) lines.push("", ...jointFacts({ check: item.joint_check }, t).map(line => "- " + line));
    else if (evidence.joint) lines.push("", ...jointFacts(record(evidence.joint), t).map(line => "- " + line));
    else if (item.last_joint_attempt) lines.push("", t("Last joint check"), "",
      ...jointFacts(record(item.last_joint_attempt), t).map(line => "- " + line));
    const file = record(item.file_version);
    if (file.path) lines.push("", plain(file.path) + " · v" + number(file.publication_version));
    const refs: string[] = [];
    if (compactRequirement(original) !== original) refs.push(t("Original requirement") + " · " + plain(original));
    if (reply.id || evidence.message_id) refs.push(t("Original reply") + " · " +
      plain(reply.id || evidence.message_id) + " · v" + number(reply.version || evidence.message_version));
    const snapshot = plain(item.snapshot_digest || evidence.snapshot_digest);
    if (snapshot) refs.push(t("Verification snapshot") + " · " + snapshot);
    const processes = item.process_ids ?? evidence.process_ids;
    if (Array.isArray(processes) && processes.length)
      refs.push(t("Verification evidence") + " · " + processes.map(plain).join(", "));
    for (const peer of peers) {
      const prefix = plain(peer.workspace_name) + " · ";
      refs.push(prefix + t("Original reply") + " · " + plain(peer.message_id) + " · v" + number(peer.message_version));
      if (peer.snapshot_digest) refs.push(prefix + t("Verification snapshot") + " · " + plain(peer.snapshot_digest));
      if (Array.isArray(peer.process_ids) && peer.process_ids.length)
        refs.push(prefix + t("Verification evidence") + " · " + peer.process_ids.map(plain).join(", "));
    }
    if (refs.length) references.push(["", "### " + (i + 1) + ". " + name, "", ...refs.map(ref => "- " + ref)]);
  }
  if (!rows.length) lines.push("", t("No delivery requirements."));
  if (pending.length) lines.push("", "## " + t("Workspace-reported results pending acceptance"));
  for (const { report, verification } of pending) {
    lines.push("", "### " + plain(report.workspace_name), "",
      verification === "incomplete" ? t("Verification incomplete") : t("Awaiting verification evidence"),
      "", quoteAnswer(text(report.summary)), "",
      plain(report.created_at) + " · " + plain(report.id) + " · v" + number(report.version) + " · " + plain(report.digest));
  }
  for (const [i, { source: reply, requirements, body }] of answers.entries()) {
    if (i % 4 === 0) {
      const range = answers.length > 4 ? ` · ${i + 1}–${Math.min(i + 4, answers.length)}` : "";
      lines.push("", "## " + t("Workspace results") + range);
    }
    lines.push("", "### " + plain(reply.workspace) + " · " + t("Requirement") + " " + requirements.join(", "), "",
      body ? quoteAnswer(body) : t("Source unavailable"));
  }
  const notes = record(info.reporting).notes;
  if (Array.isArray(notes) && notes.length)
    lines.push("", "## " + t("Report note"), "", ...notes.map(note => "- " + plain(note)));
  lines.push("", "## " + t("Technical details"), "", t("Source revision") + " · " + number(info.input_revision),
    "", t("Requirements revision") + " · " + number(info.requirements_revision));
  if (published) lines.push("", t("Delivery receipt") + " · " + plain(info.id));
  for (const [index, group] of references.entries()) {
    if (index && index % 40 === 0) lines.push("", "## " + t("Technical details") + " · " + (index + 1));
    lines.push(...group);
  }
  for (const report of records(info.joint_reports)) {
    if (report.artifact_id) lines.push("", t("Original JSON") + " · " + plain(report.artifact_id));
  }
  return lines.join("\n") + "\n";
}

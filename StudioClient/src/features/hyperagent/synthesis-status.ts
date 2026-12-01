import { record, records, text, type RecordValue } from "../../state/records";

export function synthesisLabel(decision: RecordValue): string {
  if (decision.status === "verified") return "Coordinator verification passed";
  if (decision.reason === "missing_workspace_result") return "Waiting for published workspace findings";
  if (decision.reason === "invalid_synthesis_citation") return "A citation could not be verified";
  if (decision.reason === "unsupported_synthesis_decision") return "The findings do not support this decision";
  if (decision.status === "blocked") return "Coordinator decision blocked";
  if (decision.status === "reviewing") return "Reviewing workspace findings";
  return "Awaiting verification evidence";
}

export function synthesisRequirements(decision: RecordValue): string {
  return Array.isArray(decision.requirements) ? decision.requirements.map(value => text(value)).join("\n") : "";
}

export function synthesisSources(decision: RecordValue) {
  const groups = new Map<string, { source: RecordValue; passages: string[] }>();
  for (const citation of records(decision.citations)) {
    const source = record(citation.source);
    const key = JSON.stringify([source.task_id, source.id, source.version, source.digest]);
    const group = groups.get(key) ?? { source, passages: [] };
    group.passages.push(text(citation.quote));
    groups.set(key, group);
  }
  return [...groups.values()].sort((a, b) => text(a.source.task_id).localeCompare(text(b.source.task_id)));
}

import { record, records, text, type RecordValue } from "../../../packages/client-core/records";

const reviewIssues: Record<string, string> = {
  synthesis_incorrect_fact: "A finding conflicts with the workspace evidence",
  synthesis_missing_requirement: "The decision omits a requested deliverable",
  synthesis_citation_mismatch: "The decision could not be verified against its citations",
  synthesis_claim_bindings_incomplete: "Some decision statements are missing matching citation numbers",
  synthesis_unsupported_citation: "A cited passage does not support the claim",
  synthesis_execution_scope: "The execution record does not support the claimed action or permission",
  synthesis_unsupported_action: "The evidence does not support the proposed action",
};

export function synthesisLabel(decision: RecordValue): string {
  if (decision.status === "verified") return "Coordinator verification passed";
  if (decision.reason === "workspace_acceptance_incomplete") return "Delivery did not pass acceptance";
  if (decision.reason === "missing_workspace_result") return "Waiting for published workspace findings";
  if (decision.reason === "invalid_synthesis_citation") return "A citation could not be verified";
  if (decision.reason === "unsupported_synthesis_decision") return "The findings do not support this decision";
  if (decision.status === "blocked") return reviewIssues[text(decision.reason)] ?? "Coordinator decision blocked";
  if (decision.status === "reviewing") return "Reviewing workspace findings";
  return "Awaiting verification evidence";
}

export function synthesisRequirements(decision: RecordValue): string {
  return Array.isArray(decision.requirements) ? decision.requirements.map(value => text(value)).join("\n") : "";
}

export function synthesisSources(decision: RecordValue) {
  const groups = new Map<string, { source: RecordValue; passages: string[]; claims: Set<number> }>();
  for (const citation of records(decision.citations)) {
    const source = record(citation.source);
    const key = JSON.stringify([source.task_id, source.id, source.version, source.digest]);
    const group = groups.get(key) ?? { source, passages: [], claims: new Set<number>() };
    group.passages.push(text(citation.quote));
    if (Array.isArray(citation.claim_numbers)) {
      for (const claim of citation.claim_numbers) {
        if (typeof claim === "number" && Number.isInteger(claim) && claim > 0) group.claims.add(claim);
      }
    }
    groups.set(key, group);
  }
  return [...groups.values()].sort((a, b) => text(a.source.task_id).localeCompare(text(b.source.task_id)));
}

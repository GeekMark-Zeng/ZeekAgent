import { record, records, text, type RecordValue } from "../../../packages/client-core/records";

export function verificationOutcome(task: RecordValue, run?: RecordValue) {
  if (
    !["succeeded", "accepted"].includes(text(task.status)) ||
    (task.managed_by !== "verification" &&
      record(task.contract).purpose !== "verification")
  )
    return undefined;
  for (const phase of records(run?.phases).reverse()) {
    for (const value of Object.values(record(record(phase.details).reports))) {
      const evidence = record(value);
      if (evidence.invocation_id !== task.invocation_id) continue;
      const checked = text(record(evidence.report).status);
      if (["passed", "failed", "blocked", "skipped"].includes(checked))
        return evidence.stale ? "unverified" : checked;
    }
  }
  const status = text(record(record(task.result).structured_result).status);
  if (status === "passed" && task.managed_by === "verification")
    return "reported";
  return ["passed", "failed", "blocked", "skipped"].includes(status)
    ? status
    : "unverified";
}

export function taskStatus(
  task: RecordValue,
  outcome = verificationOutcome(task),
) {
  if (outcome) {
    if (
      outcome === "passed" &&
      task.managed_by !== "verification" &&
      task.status === "succeeded"
    )
      return "Awaiting acceptance";
    const checks: Record<string, string> = {
      passed: "Check passed",
      failed: "Check failed",
      blocked: "Check blocked",
      skipped: "Check skipped",
      unverified: "Check unverified",
      reported: "Check submitted",
    };
    return checks[outcome];
  }
  const labels: Record<string, string> = {
    queued: "Queued",
    running: "Running",
    blocked: "Blocked",
    succeeded: "Awaiting acceptance",
    accepted: "Accepted",
    failed: "Failed",
    cancelling: "Stopping",
    cancelled: "Cancelled",
    unknown: "Recovery required",
  };
  return labels[text(task.status)] || text(task.status);
}

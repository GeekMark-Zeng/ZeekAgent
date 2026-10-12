import { text, type RecordValue } from "../../state/records";

export function taskStatus(task: RecordValue) {
  if (
    task.managed_by === "verification" &&
    ["succeeded", "accepted"].includes(text(task.status))
  )
    return "Check completed";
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

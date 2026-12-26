import type { OperationId } from "../../../../packages/client-sdk/generated/operation-types";
import { record, records } from "../../../../packages/client-core/records";

export type ProfileAccess = "checking" | "history" | "live";

// Keep the renderer's review surface narrower than the service's read-only API.
// An external capabilities document cannot grant extra local operations.
const reviewReads = new Set<OperationId>([
  "getSession",
  "getRun",
  "listWorkspaces",
  "listSessions",
  "listMessages",
  "listSessionRuns",
  "listCheckpoints",
  "getCheckpointDetails",
  "getRunChanges",
  "getRunChangeDiff",
  "getHyperAgent",
  "listHyperConversations",
  "listHyperConversationTurns",
  "listHyperObjectives",
  "getHyperObjective",
  "listHyperConversationInputs",
  "listHyperNotifications",
  "listHyperObjectiveInputs",
  "listHyperRequirements",
  "listHyperTasks",
  "getHyperTask",
  "listHyperTaskReports",
]);

export function profileAllows(access: ProfileAccess, operation: OperationId) {
  return (
    access === "live" ||
    operation === "getHealth" ||
    operation === "getCapabilities" ||
    (access === "history" && reviewReads.has(operation))
  );
}

export function reviewSignal(response: unknown) {
  const diagnostics = records(record(response).diagnostics).filter((row) => row.code === "history_review");
  if (diagnostics.length === 0) return "absent";
  return diagnostics.every((row) => record(row.details).read_only === true) ? "confirmed" : "invalid";
}

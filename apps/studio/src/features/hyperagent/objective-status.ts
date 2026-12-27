import { number, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import type { IconName } from "../../../../../packages/design-system/ui";
import { planStatus } from "./PlanReceipt";
import { directoryStatuses } from "./directory-status";

export function executionOnly(detail: RecordValue) {
  return detail.closure === "completed" && !detail.review_required && !detail.completion;
}

export function objectiveStatus(
  objective: RecordValue, view: "history" | "detail",
): { label: string; tone: string; icon: IconName } {
  if (objective.intent === "stopped") return { label: "Stopped", tone: "muted", icon: "stop" };
  if (objective.intent === "paused") return { label: "Paused", tone: "waiting", icon: "pause" };
  if (objective.review_required)
    return { label: "Recovery review required", tone: "attention", icon: "history" };
  if (view === "detail" && executionOnly(objective))
    return { label: "Workspace execution finished", tone: "success", icon: "success" };
  if (objective.closure === "completed")
    return { label: "Objective delivered", tone: "success", icon: "success" };
  if (record(objective.synthesis).reason === "workspace_acceptance_incomplete")
    return { label: "Delivery did not pass acceptance", tone: "attention", icon: "warning" };
  const directory = directoryStatuses[text(objective.directory_status)];
  if (directory) return directory;
  if (view === "history")
    return { label: objective.closure === "open" ? "Awaiting delivery" : "", tone: "muted", icon: "chat" };
  const planning = text(record(objective.planning).status);
  if (planning === "proposed" && number(objective.unassigned_required) > 0)
    return { label: "Acceptance owners still needed ({count})", tone: "attention", icon: "warning" };
  if (planning === "proposed" && number(objective.work_item_count) > 0)
    return { label: "Tracking workspace assignments", tone: "active", icon: "branch" };
  const blocked = planning === "blocked";
  return {
    label: planStatus(planning) || "Awaiting coordination",
    tone: blocked ? "attention" : "active",
    icon: blocked ? "warning" : "activity",
  };
}

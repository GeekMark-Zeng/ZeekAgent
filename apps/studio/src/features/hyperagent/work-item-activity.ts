import type { IconName } from "../../../../../packages/design-system/ui";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";

export const activityLabels: Record<string, string> = {
  ready: "Ready for dispatch",
  dispatched: "Dispatched to workspace",
  dispatch_blocked: "Workspace dispatch blocked",
  waiting_dependency: "Waiting for upstream delivery",
  waiting_session: "Waiting for the selected session",
  awaiting_revalidation: "Waiting to verify updated inputs",
  awaiting_plan: "Awaiting a current plan",
  optional_deferred: "Optional work deferred",
  registered: "Work item registered",
  paused: "Paused",
  stopped: "Stopped",
  detached: "Detached from HyperAgent",
  review_required: "Recovery review required",
  workspace_unavailable: "Workspace unavailable",
  workspace_dispatch_paused: "Workspace dispatch paused",
  session_unavailable: "Session unavailable",
  queued: "Queued in workspace",
  preparing_workspace: "Preparing workspace",
  waiting_capacity: "Waiting for an execution slot",
  resume_waiting_capacity: "Waiting for a slot to resume",
  approved_waiting_capacity: "Approved · waiting for a slot",
  running: "Running",
  waiting_input: "Waiting for input",
  waiting_approval: "Waiting for approval",
  verifying_checkpoint: "Waiting for checkpoint verification",
  checking_startup: "Checking after restart",
  resume_queued: "Waiting to resume",
  run_paused: "Execution paused",
  stopping: "Stopping",
  execution_finished: "Execution finished",
  execution_failed: "Execution failed",
};

export function activityAppearance(state: string): {
  icon: IconName;
  tone: string;
  busy?: boolean;
} {
  switch (state) {
    case "running":
    case "preparing_workspace":
    case "checking_startup":
    case "verifying_checkpoint":
      return { icon: "sync", tone: "active", busy: true };
    case "waiting_input":
    case "waiting_approval":
      return {
        icon: state === "waiting_input" ? "chat" : "shield",
        tone: "attention",
      };
    case "dispatch_blocked":
    case "review_required":
    case "workspace_unavailable":
    case "session_unavailable":
      return { icon: "warning", tone: "attention" };
    case "execution_failed":
      return { icon: "warning", tone: "error" };
    case "execution_finished":
      return { icon: "success", tone: "success" };
    case "waiting_dependency":
    case "awaiting_revalidation":
      return { icon: "branch", tone: "waiting" };
    case "waiting_capacity":
    case "waiting_session":
    case "resume_waiting_capacity":
    case "approved_waiting_capacity":
      return { icon: "clock", tone: "waiting" };
    case "paused":
    case "optional_deferred":
    case "workspace_dispatch_paused":
    case "run_paused":
      return { icon: "pause", tone: "muted" };
    case "stopped":
    case "stopping":
      return { icon: "stop", tone: "muted" };
    case "ready":
    case "dispatched":
      return { icon: "play", tone: "active" };
    default:
      return { icon: "clock", tone: "muted" };
  }
}

export function assignmentActivity(goal: string, targets: RecordValue[], tasks: RecordValue[]) {
  const byId = new Map(tasks.map(task => [text(task.id), task]));
  const states = new Map<string, string>();
  const working = new Set<string>();
  for (const target of targets) {
    const id = text(target.work_item_id);
    const task = byId.get(id);
    const workspace = record(target.workspace);
    if (target.state !== "registered" || !task || task.objective_id !== goal || task.workspace_id !== workspace.id) {
      continue;
    }
    const activity = text(task.activity);
    states.set(id, activity);
    const name = text(workspace.name) || text(task.workspace_name) || text(target.workspace_reference);
    if (name && activity === "running") working.add(name);
  }
  return { states, working: [...working] };
}

import { record, text, type RecordValue } from "../../../packages/client-core/records";
import { taskStatus, verificationOutcome } from "./task-status";

export function agentExecutionStatus(
  invocation: RecordValue,
  task: RecordValue | undefined,
  run: RecordValue,
  connected: boolean,
  streamState?: string,
) {
  const status = text(invocation.status);
  const taskState = text(task?.status);
  const current = invocation.run_id === run.id;
  const display = (label: string, indicator = "agent-idle") => ({
    label,
    indicator,
  });
  if (task && ["accepted", "succeeded"].includes(taskState)) {
    const outcome = verificationOutcome(task, run);
    const indicators: Record<string, string> = {
      passed: "agent-finished",
      failed: "agent-warning",
      blocked: "agent-warning",
      skipped: "agent-idle",
      unverified: "agent-warning",
      reported: "agent-idle",
    };
    return display(
      taskStatus(task, outcome),
      indicators[outcome || ""] || "agent-finished",
    );
  }
  if (taskState === "unknown")
    return display("Recovery required", "agent-warning");
  if (
    taskState === "blocked" &&
    record(task?.result).service_shutdown &&
    !record(task?.result).constraint_suspended
  )
    return display("Execution interrupted", "agent-warning");
  if (task && taskState === "blocked")
    return display(taskStatus(task), "agent-warning");
  if (status === "succeeded" && taskState === "failed")
    return display("Delivery not accepted", "agent-warning");
  if (status === "failed" || taskState === "failed")
    return display("Failed", "agent-error");
  if (status === "cancelled" || taskState === "cancelled")
    return display("Cancelled");
  if (status === "succeeded") return display("Finished", "agent-finished");
  if (current && run.status === "paused") return display("Run paused");
  if (
    current &&
    ["failed", "cancelled", "succeeded", "recovery_required"].includes(
      text(run.status),
    )
  )
    return display("Execution interrupted", "agent-warning");
  if (!connected || ["disconnected", "failed"].includes(streamState || ""))
    return display("Run updates unavailable");
  if (
    ["reconnecting", "recovering", "reset_required"].includes(streamState || "")
  )
    return display("Reconnecting to run updates");
  const waiting: Record<string, string> = {
    waiting_input: "Waiting for input",
    waiting_approval: "Waiting for approval",
    paused: "Run paused",
    recovery_required: "Recovery required",
  };
  if (waiting[status]) return display(waiting[status]);
  if (taskState === "queued" || status === "queued") return display("Queued");
  if (status === "running" || status === "cancelling")
    return display(
      taskState === "cancelling" || status === "cancelling"
        ? "Stopping"
        : "Running",
      "agent-active",
    );
  return display("Run updates unavailable");
}

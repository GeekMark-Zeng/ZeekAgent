import { useRef, useState } from "react";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  number,
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { WorkItemExecutionSettings } from "./WorkItemExecutionSettings";
import { permissionLabels as permissions } from "../../../../../packages/client-core/shared/permission-options";

type Action =
  "pauseHyperTask" | "resumeHyperTask" | "stopHyperTask" | "detachHyperTask" | "setHyperTaskPriority";

export function TaskControls({
  task,
  workspaceRun,
}: {
  task: RecordValue;
  workspaceRun?: RecordValue;
}) {
  const { api } = useClient();
  const state = useQuery("getHyperAgent");
  const t = useTranslation();
  const { preferences } = usePreferences();
  const [pending, setPending] = useState(false);
  const [confirmation, setConfirm] = useState<{
    action: Action;
    subject: string;
  } | null>(null);
  const [error, setError] = useState("");
  const attempt = useRef<{ scope: string; key: string } | null>(null);
  const managed = task.management_state === "managed";
  const epoch = text(state.row.database_epoch);
  const [priorityReceipt, setPriorityReceipt] = useState<{
    epoch: string;
    item: string;
    version: number;
    urgent: boolean;
  } | null>(null);
  const priority =
    priorityReceipt?.epoch === epoch &&
    priorityReceipt.item === task.id &&
    priorityReceipt.version > number(task.version)
      ? priorityReceipt
      : null;
  const urgent = priority?.urgent ?? (task.priority === "urgent");
  const queueVersion = priority?.version ?? number(task.version);
  const inQueue =
    !workspaceRun && !task.session_id && task.intent === "active" &&
    task.objective_intent === "active" && !!task.permission_ceiling && !task.dispatch_reason &&
    ["ready", "waiting_capacity", "waiting_dependency", "waiting_session"].includes(text(task.activity));
  const ready = new Date(text(task.ready_since));
  const readyTime = Number.isFinite(ready.getTime()) ? ready.toLocaleString(preferences.language, {
    dateStyle: "short", timeStyle: "short",
  }) : "";
  const subject = JSON.stringify([
    epoch,
    task.id,
    task.version,
    task.run_id,
    workspaceRun?.id,
  ]);
  const confirm =
    confirmation?.subject === subject ? confirmation.action : null;
  const canControl = managed && epoch && number(task.version) > 0;
  const stopped = task.intent === "stopped";
  const deferred = task.activity === "optional_deferred";
  const objectiveStopped = task.objective_intent === "stopped";
  const settledAfterStop = objectiveStopped &&
    ["execution_finished", "execution_failed", "stopped"].includes(text(task.activity));
  const locked = objectiveStopped || task.state === "review_required";

  async function send(action: Action) {
    if (!canControl || pending) return;
    if (
      (action === "stopHyperTask" || action === "detachHyperTask") &&
      confirm !== action
    ) {
      setConfirm({ action, subject });
      setError("");
      return;
    }
    const changePriority = action === "setHyperTaskPriority";
    const scope = JSON.stringify([subject, action, changePriority && [queueVersion, urgent]]);
    if (attempt.current?.scope !== scope)
      attempt.current = { scope, key: crypto.randomUUID() };
    setPending(true);
    setError("");
    try {
      const response = await api.mutate(action, {
        path: { task_id: text(task.id) },
        headers: {
          ...versionHeaders(changePriority ? { version: queueVersion } : task),
          "Idempotency-Key": attempt.current.key,
        },
        body: {
          database_epoch: epoch,
          objective_id: text(task.objective_id),
          ...(changePriority && { priority: urgent ? "normal" : "urgent" }),
          ...(workspaceRun && {
            session_id: text(workspaceRun.session_id),
            run_id: text(workspaceRun.id),
          }),
        },
      });
      if (changePriority) {
        const receipt = record(response.data);
        if (receipt.task_id === task.id && receipt.objective_id === task.objective_id) {
          setPriorityReceipt({
            epoch,
            item: text(receipt.task_id),
            version: number(receipt.version),
            urgent: receipt.priority === "urgent",
          });
        }
      }
      setConfirm(null);
      attempt.current = null;
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
      api.refresh("getHyperTask", { task_id: text(task.id) });
    } finally {
      setPending(false);
    }
  }

  if (!task.management_state) return null;
  return (
    <Localized>
      <section className="hyper-task-controls">
        {!workspaceRun && task.management_state === "detached" && (
          <strong>Detached from HyperAgent</strong>
        )}
        {!workspaceRun && !!task.run_id && !settledAfterStop && (
          <p>
            <span>{t("Run permission")}</span> ·{" "}
            <b>
              {t(
                permissions[text(task.run_permission)] ||
                  "Permission needs review",
              )}
            </b>
          </p>
        )}
        {!workspaceRun &&
          task.intent === "paused" &&
          task.activity !== "paused" && <p>Follow-up paused</p>}
        {managed && inQueue && <div className="hyper-queue-priority">
          {readyTime ? <span className="hyper-queue-since">
            <Glyph name="clock" size={13} />
            <span>{t("Ready since")}</span>
            <time dateTime={text(task.ready_since)} title={readyTime} aria-label={readyTime} data-no-i18n>
              {ready.toDateString() === new Date().toDateString()
                ? ready.toLocaleTimeString(preferences.language, { timeStyle: "short" }) : readyTime}
            </time>
          </span> : <span>{t("Queue priority")}</span>}
          <button type="button" className="hyper-priority-button" aria-pressed={urgent}
            aria-label={t("Prioritize")} title={t("Prioritize within this workspace")}
            disabled={!canControl || pending} onClick={() => void send("setHyperTaskPriority")}>
            <Glyph name="priority" size={14} weight={urgent ? "fill" : "regular"} />
            {t(urgent ? "Prioritized" : "Prioritize")}
          </button>
        </div>}
        {managed && <WorkItemExecutionSettings task={task} epoch={epoch} enabled={state.row.enabled !== false} />}
        {managed && (
          <div role="group" aria-label={t("Work item controls")}>
            {confirm ? (
              <>
                <p>
                  {confirm === "detachHyperTask"
                    ? "The workspace execution keeps its current permission limits."
                    : "Stop the queued or active execution for this work item?"}
                </p>
                <button
                  type="button"
                  className="text-button"
                  disabled={pending}
                  onClick={() => void send(confirm)}
                >
                  {confirm === "detachHyperTask"
                    ? "Confirm detach"
                    : "Confirm stop"}
                </button>
                <button
                  type="button"
                  className="text-button"
                  disabled={pending}
                  onClick={() => setConfirm(null)}
                >
                  Cancel
                </button>
              </>
            ) : (
              <>
                {!locked && !stopped && !deferred && task.intent === "active" && (
                  <button
                    type="button"
                    className="text-button"
                    disabled={!canControl || pending}
                    onClick={() => void send("pauseHyperTask")}
                  >
                    <Glyph name="pause" size={13} /> Pause follow-up
                  </button>
                )}
                {!locked &&
                  (deferred || task.intent === "paused" ||
                    stopped ||
                    task.activity === "execution_failed" ||
                    (task.activity === "review_required" &&
                      !!task.dispatch_reason)) &&
                  task.objective_intent === "active" && (
                    <button
                      type="button"
                      className="text-button"
                      disabled={!canControl || pending || state.row.enabled === false}
                      onClick={() => void send("resumeHyperTask")}
                    >
                      <Glyph name="play" size={13} />
                      {deferred ? t("Start optional work") : t("Resume follow-up")}
                    </button>
                  )}
                {!stopped && !locked && (
                  <button
                    type="button"
                    className="text-button"
                    disabled={!canControl || pending}
                    onClick={() => void send("detachHyperTask")}
                  >
                    Detach from HyperAgent
                  </button>
                )}
                {!stopped && task.objective_intent !== "stopped" && (
                  <button
                    type="button"
                    className="text-button"
                    disabled={!canControl || pending}
                    onClick={() => void send("stopHyperTask")}
                  >
                    <Glyph name="stop" size={13} /> Stop task
                  </button>
                )}
              </>
            )}
          </div>
        )}
        {error && (
          <p role="alert" className="hyper-read-error" data-no-i18n>
            {error}
          </p>
        )}
      </section>
    </Localized>
  );
}

export function WorkspaceCoordination({ run }: { run: RecordValue }) {
  const t = useTranslation();
  const limit = record(run.execution_limit);
  const item = text(limit.work_item_id);
  const info = useQuery("getHyperTask", { path: { task_id: item } }, !!item);
  if (!item && !run.execution_limit_ref) return null;
  const task = info.row;
  const linked = task.session_id === run.session_id && task.run_id === run.id;
  const releasedParent =
    !!task.run_id &&
    (task.run_id === run.retry_of_run_id || task.run_id === run.origin_run_id);
  const detached =
    task.management_state === "detached" &&
    task.session_id === run.session_id &&
    (linked || releasedParent);
  const stopped = linked && task.objective_intent === "stopped";
  const managed = linked && task.management_state === "managed" && !stopped;
  const managedLabel = task.intent === "paused" ? "Follow-up paused" : "Managed by HyperAgent";
  const label = detached
    ? "Detached from HyperAgent"
    : stopped
      ? "Coordination stopped"
      : managed ? managedLabel : "Workspace execution";
  const saved =
    (!linked || stopped) &&
    !!limit.id &&
    limit.id === run.execution_limit_ref &&
    !!permissions[text(limit.permission_level)];
  const level = saved ? text(limit.permission_level) : linked ? text(task.run_permission) : "";
  const status = (
    <>
      <span>{t(label)}</span>
      <small>
        {saved && (
          <>
            <span>{t("Recorded Run limit")}</span> ·{" "}
          </>
        )}
        <span>{t(permissions[level] || "Permission needs review")}</span>
      </small>
    </>
  );
  if (!managed)
    return (
      <div className="workspace-coordination workspace-coordination-status">
        {status}
        {info.error && <p role="alert">{info.error.message}</p>}
      </div>
    );
  return (
    <details className="workspace-coordination">
      <summary>{status}</summary>
      <TaskControls
        key={item + String(run.id)}
        task={task}
        workspaceRun={run}
      />
      {info.error && <p role="alert">{info.error.message}</p>}
    </details>
  );
}

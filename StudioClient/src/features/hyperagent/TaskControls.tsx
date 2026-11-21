import { useRef, useState } from "react";
import { Localized, useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  number,
  record,
  text,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Glyph } from "../../ui";
import { WorkItemExecutionSettings } from "./WorkItemExecutionSettings";

type Action =
  "pauseHyperTask" | "resumeHyperTask" | "stopHyperTask" | "detachHyperTask";
const permissions: Record<string, string> = {
  workspace_readonly: "Workspace read-only",
  workspace_full: "Workspace access",
  full: "Full access",
};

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
  const [pending, setPending] = useState(false);
  const [confirmation, setConfirm] = useState<{
    action: Action;
    subject: string;
  } | null>(null);
  const [error, setError] = useState("");
  const attempt = useRef<{ scope: string; key: string } | null>(null);
  const managed = task.management_state === "managed";
  const epoch = text(state.row.database_epoch);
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
  const locked =
    task.objective_intent === "stopped" || task.state === "review_required";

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
    const scope = JSON.stringify([subject, action]);
    if (attempt.current?.scope !== scope)
      attempt.current = { scope, key: crypto.randomUUID() };
    setPending(true);
    setError("");
    try {
      await api.mutate(action, {
        path: { task_id: text(task.id) },
        headers: {
          ...versionHeaders(task),
          "Idempotency-Key": attempt.current.key,
        },
        body: {
          database_epoch: epoch,
          objective_id: text(task.objective_id),
          ...(workspaceRun && {
            session_id: text(workspaceRun.session_id),
            run_id: text(workspaceRun.id),
          }),
        },
      });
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
        {!workspaceRun && !!task.run_id && (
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
        {managed && <WorkItemExecutionSettings task={task} epoch={epoch} />}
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
                {!locked && !stopped && task.intent === "active" && (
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
                  (task.intent === "paused" ||
                    stopped ||
                    task.activity === "execution_failed" ||
                    (task.activity === "review_required" &&
                      !!task.dispatch_reason)) &&
                  task.objective_intent === "active" && (
                    <button
                      type="button"
                      className="text-button"
                      disabled={!canControl || pending}
                      onClick={() => void send("resumeHyperTask")}
                    >
                      <Glyph name="play" size={13} /> Resume follow-up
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
  const managed = linked && task.management_state === "managed";
  const label = detached
    ? "Detached from HyperAgent"
    : managed
      ? task.intent === "paused"
        ? "Follow-up paused"
        : "Managed by HyperAgent"
      : "Workspace execution";
  const saved =
    !linked &&
    !!limit.id &&
    limit.id === run.execution_limit_ref &&
    !!permissions[text(limit.permission_level)];
  const level = linked
    ? text(task.run_permission)
    : saved
      ? text(limit.permission_level)
      : "";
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

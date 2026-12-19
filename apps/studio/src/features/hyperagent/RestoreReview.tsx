import { useRef, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { number, record, text, versionHeaders, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { MenuSelect } from "../shared/MenuSelect";
import { Pager, useCoordinationPage } from "./CoordinationPage";
import { RestoreFiles } from "./RestoreFiles";
import { permissionOptions } from "../../../../../packages/client-core/shared/permission-options";
import "./restore-review.css";

const reasons: Record<string, string> = {
  new_instruction_allowed: "No earlier execution was recorded.",
  stopped: "The recorded stop remains in effect.",
  execution_recorded: "Execution was recorded. Check its results before issuing more work.",
  unknown_effects: "Work in this workspace still has an unresolved result.",
  workspace_changed: "The workspace binding changed.",
  history_unavailable: "The previous database could not confirm this work.",
  scope_changed: "The instructions or execution scope changed.",
  requires_reconciliation: "The earlier permissions or deliveries still need review.",
  dependency_review_required:
    "Review the original dependency or file handoff before continuing this work item.",
  partially_readmitted:
    "Selected work items have fresh instructions. The remaining work is still under review.",
  task_already_continued: "A fresh instruction was accepted for this work item.",
  permission_ceiling_exceeded: "Choose a permission within the reviewed scope.",
  dispatch_disabled: "Workspace dispatch is disabled.",
  readmitted: "A new instruction was accepted for this objective.",
};
const intents: Record<string, string> = { active: "Active", paused: "Paused", stopped: "Stopped" };
const runStates: Record<string, string> = {
  succeeded: "Succeeded",
  failed: "Failed",
  cancelled: "Cancelled",
  running: "Running",
  queued: "Queued",
  paused: "Paused",
  recovery_required: "Recovery required",
  cancelling: "Stopping",
  waiting_approval: "Waiting for approval",
  waiting_input: "Waiting for input",
};

function Evidence({ value }: { value: unknown }) {
  const t = useTranslation();
  const fact = record(value);
  if (!fact.workspace_id) return <>{t("No matching record")}</>;
  return (
    <>
      <span>
        {number(fact.run_count)
          ? t(runStates[text(fact.run_status)] || "Execution recorded")
          : t("No recorded run")}
      </span>
      {number(fact.succeeded_operations) > 0 && (
        <span>
          {t("{count} successful operations").replace("{count}", String(number(fact.succeeded_operations)))}
        </span>
      )}
      {number(fact.unsettled_operations) > 0 && (
        <span>
          {t("{count} unsettled operations").replace("{count}", String(number(fact.unsettled_operations)))}
        </span>
      )}
      {number(fact.published_files) > 0 && (
        <span>
          {t("{count} files with receipts").replace("{count}", String(number(fact.published_files)))}
        </span>
      )}
      {!!fact.unsettled_operation_id && <code data-no-i18n>{text(fact.unsettled_operation_id)}</code>}
    </>
  );
}

function TaskComparison({
  row,
  goalId,
  children,
}: {
  row: RecordValue;
  goalId: string;
  children?: React.ReactNode;
}) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const fact = record(row.backup || row.last_known);
  return (
    <li>
      <button
        type="button"
        aria-expanded={open}
        className="hyper-restore-task"
        onClick={() => setOpen(!open)}
      >
        <Glyph name={open ? "caret" : "chevron"} size={12} />
        <span>
          <strong data-no-i18n>{text(fact.workspace_name)}</strong>
          <span data-no-i18n>{text(fact.outcome)}</span>
        </span>
      </button>
      {open && (
        <div className="hyper-restore-evidence">
          <code data-no-i18n>{text(fact.workspace_root)}</code>
          <dl>
            <div>
              <dt>{t("At backup")}</dt>
              <dd>
                <Evidence value={row.backup} />
              </dd>
            </div>
            <div>
              <dt>{t("Before restore")}</dt>
              <dd>
                <Evidence value={row.last_known} />
              </dd>
            </div>
          </dl>
          {row.continued_input_id ? (
            <p role="status">{t("A fresh instruction was accepted for this work item.")}</p>
          ) : (
            row.reason !== "new_instruction_allowed" && (
              <p>{t(reasons[text(row.reason)] || "Recovery review required")}</p>
            )
          )}
          {children}
          {number(row.file_count) > 0 && (
            <RestoreFiles
              count={number(row.file_count)}
              scope={{ objective_id: goalId, task_id: text(row.task_id) }}
            />
          )}
        </div>
      )}
    </li>
  );
}

function RestoreInstruction({
  goal,
  review,
  task,
  reload,
}: {
  goal: RecordValue;
  review: RecordValue;
  task?: RecordValue;
  reload: () => Promise<unknown>;
}) {
  const t = useTranslation();
  const { api } = useClient();
  const [permission, setPermission] = useState("workspace_readonly");
  const [instruction, setInstruction] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<{ identity: string; key: string } | null>(null);
  async function submit() {
    if (pending || !instruction.trim()) return;
    const body = {
      database_epoch: review.database_epoch,
      restore_review: {
        restore_id: text(review.restore_id),
        review_digest: text(review.review_digest),
        remaining_instruction: instruction.trim(),
        ...(task && { task_id: text(task.task_id), permission_level: permission }),
      },
    };
    const identity = JSON.stringify([goal.id, goal.version, body]);
    if (request.current?.identity !== identity) request.current = { identity, key: crypto.randomUUID() };
    setPending(true);
    setError("");
    try {
      await api.mutate("resumeHyperObjective", {
        path: { objective_id: text(goal.id) },
        query: { plan_view: "summary" },
        body,
        headers: { ...versionHeaders(goal), "Idempotency-Key": request.current.key },
      });
      request.current = null;
      setInstruction("");
      await reload();
    } catch (failure) {
      const details = record(record(record(failure).detail).details);
      const reason = text(record(details.service).reason) || text(details.reason);
      setError(
        reasons[reason] ? t(reasons[reason]) : failure instanceof Error ? failure.message : String(failure),
      );
      void reload().catch(() => {});
    } finally {
      setPending(false);
    }
  }
  return (
    <>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <label>
          {t("Remaining work")}
          <textarea
            value={instruction}
            rows={3}
            disabled={pending}
            onChange={(event) => setInstruction(event.target.value)}
          />
        </label>
        {task && (
          <MenuSelect
            icon="shield"
            label="Permission for this instruction"
            value={permission}
            disabled={pending}
            options={permissionOptions(task.permission_ceiling, t)}
            onChange={setPermission}
          />
        )}
        <Button type="submit" primary icon="play" disabled={!instruction.trim() || pending}>
          {task ? t("Continue this work item") : t("Continue with this instruction")}
        </Button>
      </form>
      {error && <p role="alert">{error}</p>}
    </>
  );
}

type ReviewProps = { goal: RecordValue; epoch: string; enabled?: boolean };

function ReviewDetails({ goal, epoch, enabled }: ReviewProps) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const page = useCoordinationPage("getHyperRestoreReview", {}, { objective_id: text(goal.id) });
  const review = page.row;
  if (page.error)
    return (
      <p role="alert">
        {page.error.message}{" "}
        <Button icon="refresh" onClick={() => void page.reload().catch(() => {})}>
          Retry
        </Button>
      </p>
    );
  if (!page.loaded) return <p role="status">{t("Loading…")}</p>;
  const matches =
    review.restore_id === goal.restore_id &&
    review.database_epoch === epoch &&
    review.objective_id === goal.id;
  const whole =
    enabled &&
    matches &&
    goal.review_required === true &&
    goal.intent !== "stopped" &&
    review.eligibility === "new_instruction_allowed" &&
    !!review.review_digest;
  const restoredAt = new Date(text(review.restored_at));
  return (
    <div className="hyper-restore-body">
      <dl>
        {Number.isFinite(restoredAt.getTime()) && (
          <div>
            <dt>{t("Restore time")}</dt>
            <dd>
              <time dateTime={text(review.restored_at)}>
                {restoredAt.toLocaleString(preferences.language, {
                  dateStyle: "short",
                  timeStyle: "short",
                })}
              </time>
            </dd>
          </div>
        )}
        <div>
          <dt>{t("At backup")}</dt>
          <dd>{t(intents[text(review.backup_intent)] || "No matching record")}</dd>
        </div>
        <div>
          <dt>{t("Before restore")}</dt>
          <dd>{t(intents[text(review.last_known_intent)] || "No matching record")}</dd>
        </div>
      </dl>
      <p className="hyper-restore-reason">
        {t(reasons[text(review.eligibility)] || "Recovery review required")}
      </p>
      {!!page.rows.length && (
        <ul>
          {page.rows.map((row) => (
            <TaskComparison row={row} goalId={text(goal.id)} key={text(row.task_id)}>
              {enabled && matches &&
                goal.review_required === true &&
                goal.intent === "active" &&
                !!review.review_digest &&
                !!row.permission_ceiling &&
                !row.continued_input_id && (
                  <RestoreInstruction goal={goal} review={review} task={row} reload={page.reload} />
                )}
            </TaskComparison>
          ))}
        </ul>
      )}
      <Pager page={page} />
      {whole && <RestoreInstruction goal={goal} review={review} reload={page.reload} />}
    </div>
  );
}

export function RestoreReview({ goal, epoch, enabled = true }: ReviewProps) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  return (
    <section className="hyper-source-checklist hyper-restore">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Glyph name={open ? "caret" : "chevron"} size={13} />
        <strong>{t("Review restored work")}</strong>
      </button>
      {open && <ReviewDetails goal={goal} epoch={epoch} enabled={enabled} />}
    </section>
  );
}

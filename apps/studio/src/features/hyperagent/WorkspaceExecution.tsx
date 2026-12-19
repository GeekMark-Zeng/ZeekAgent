import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient, type ConversationSource } from "../../state/client-context";
import {
  number,
  record,
  records,
  text,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { useVerificationBrowserState } from "../browser/use-verification-browser-state";
import { BrowserReportLink } from "./BrowserReportLink";
import { PendingOperationLinks, useRecoveryPage, type OperationSource } from "../shared/OperationRecovery";

const checkLabels: Record<string, string> = {
  passed: "Passed",
  failed: "Failed",
  blocked: "Blocked",
  skipped: "Skipped",
  missing: "Missing evidence",
  stale: "Outdated evidence",
};
const verificationLabels: Record<string, string> = {
  completed: "Verification completed",
  incomplete: "Verification incomplete",
  not_applicable: "No applicable project checks",
};
const reasonLabels: Record<string, string> = {
  execution_failed: "Failure reason",
  run_paused: "Reason for pause",
  review_required: "Reason for review",
};

function WorkItemOperations({ sessionId, runId, open }: {
  sessionId: string; runId: string; open: (source: OperationSource) => void;
}) {
  const t = useTranslation();
  const page = useRecoveryPage(sessionId, runId);
  return <div className="hyper-unresolved-operations">
    <strong>{t("Operations to reconcile")}</strong>
    <PendingOperationLinks page={page} runId={runId} onOpen={open} />
  </div>;
}

export function WorkspaceExecution({ task }: { task: RecordValue }) {
  const t = useTranslation();
  const client = useClient();
  const execution = record(task.execution);
  const runId = text(task.run_id),
    generation = number(execution.generation);
  const sessionId = text(task.session_id);
  const browser = useVerificationBrowserState(runId && generation ? sessionId : "");
  if (!runId || !generation) return null;
  const delivery = record(execution.delivery);
  const checks = records(execution.checks);
  const open = (source: ConversationSource) => {
    client.selectWorkspace(text(task.workspace_id));
    client.selectSession(text(task.session_id), source);
  };
  const verification = text(delivery.verification_status);
  const singleAcceptancePassed = verification === "completed" && checks.length === 1
    && checks[0].name === "acceptance" && checks[0].status === "passed";
  const activity = text(task.activity);
  const reason = text(execution.reason);
  const reasonLabel = reasonLabels[activity];
  return (
    <section className="hyper-execution" aria-label={t("Workspace execution")}>
      {reason && reasonLabel && (
        <aside className="hyper-execution-reason" data-tone={activity === "execution_failed" ? "error" : "attention"}
          role="note" aria-label={t(reasonLabel)}>
          <strong>{t(reasonLabel)}</strong>
          <p>{t(reason)}</p>
        </aside>
      )}
      {verification && (
        <div className="hyper-verification-heading">
          <Glyph name="checklist" size={16} />
          <strong>
            {t(singleAcceptancePassed ? "Task acceptance" : verificationLabels[verification] || verification)}
          </strong>
          {singleAcceptancePassed && <span className="hyper-check-passed">{t("Passed")}</span>}
        </div>
      )}
      {execution.has_unknown_operations === true && sessionId && (
        <WorkItemOperations key={sessionId + ":" + runId} sessionId={sessionId} runId={runId} open={open} />
      )}
      {delivery.user_ended === true && <p>{t("Ended by the user")}</p>}
      {!!execution.delivery_gap && (
        <p>{t("The published reply could not be verified.")}</p>
      )}
      {checks.length > 0 && !singleAcceptancePassed && (
        <ul className="hyper-checks">
          {checks.map((check) => (
            <li key={text(check.name)}>
              <span data-no-i18n>{check.name === "acceptance" ? t("Task acceptance") : text(check.name)}</span>
              <span className={"hyper-check-" + text(check.status)}>
                {t(checkLabels[text(check.status)] || text(check.status))}
              </span>
            </li>
          ))}
        </ul>
      )}
      {(["question", "approval"] as const).map((kind) => {
        const subjects = records(
          kind === "question" ? execution.questions : execution.approvals,
        );
        return subjects.map((subject) => (
          <button
            key={text(subject.id)}
            type="button"
            className="text-button hyper-subject"
            title={text(subject.id)}
            onClick={() =>
              open({
                kind,
                id: text(subject.id),
                runId,
                generation,
                version: number(subject.version),
              })
            }
          >
            <Glyph name={kind === "question" ? "chat" : "warning"} size={13} />
            <span>
              {t(kind === "question" ? "Open question" : "Review approval")}
            </span>
            <span data-no-i18n>{text(subject.label) || text(subject.id)}</span>
          </button>
        ));
      })}
      <div className="hyper-evidence-links">
        <BrowserReportLink task={task} report={record(task.browser_report)} />
        {browser?.executions.filter(page => page.session_id === sessionId &&
          page.run_id === runId && page.generation === generation).map(page => (
          <button key={page.id} type="button" className="text-button hyper-browser-link"
            onClick={() => open({ kind: "browser_execution", id: page.id, runId, generation })}>
            <Glyph name="globe" size={14} />
            <span>{t("Live browser")}</span>
            {!!(page.title || page.entry_path) && <span data-no-i18n>{page.title || page.entry_path}</span>}
          </button>
        ))}
        {!!delivery.message_id && (
          <button
            type="button"
            className="text-button"
            onClick={() =>
              open({
                kind: "message",
                id: text(delivery.message_id),
                runId,
                generation,
                version: number(delivery.message_version),
                digest: text(delivery.message_digest),
              })
            }
          >
            <Glyph name="chat" size={14} />{t("Open final reply")}
          </button>
        )}
        {!!execution.checkpoint_id && (
          <button
            type="button"
            className="text-button"
            onClick={() =>
              open({
                kind: "checkpoint",
                id: text(execution.checkpoint_id),
                runId,
                generation,
              })
            }
          >
            <Glyph name="history" size={14} />{t("Open checkpoint")}
          </button>
        )}
      </div>
    </section>
  );
}

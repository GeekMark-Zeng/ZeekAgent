import { useId, useState } from "react";
import { useTranslation } from "../../i18n";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { ConversationMessage } from "../conversation/ConversationMessage";
import { CoordinatorSignature } from "./CoordinationTranscript";
import { DeliveryOutcomes } from "./DeliveryOutcomes";
import { AcceptanceReport, OriginalReportFile } from "./AcceptanceReport";
import { ResultSourceLink } from "./WorkspaceReports";

const settlementLabels: Record<string, string> = {
  completed: "Verification completed",
  incomplete: "Verification incomplete",
  not_applicable: "Not applicable",
  failed: "Failed",
  cancelled: "Cancelled",
  unavailable: "No confirmed delivery receipt",
};

export function UnacceptedDelivery({ goal, objective }: { goal: string; objective: RecordValue }) {
  const t = useTranslation();
  const workspaces = records(record(objective.synthesis).workspace_assessments);
  return <ConversationMessage as="section" author="assistant" className="hyper-delivery-receipt"
    data-assessment="blocked" aria-label={t("Coordinator decision")} footer={<CoordinatorSignature />}>
    <header><Glyph name="warning" size={15} /><strong>{t("Delivery did not pass acceptance")}</strong></header>
    <p>{t("Workspace execution has finished. Required evidence is incomplete, so this delivery is not accepted.")}</p>
    {workspaces.length > 0 && <ul className="hyper-reply-sources" aria-label={t("Workspace results")}>
      {workspaces.map(workspace => {
        const result = record(workspace.result);
        const status = settlementLabels[text(workspace.status)] || "Source unavailable";
        return <li key={text(workspace.task_id)}>
          <strong data-no-i18n>{text(workspace.workspace_name)}</strong><small> · {t(status)}</small>
          {!!workspace.blocker && <p data-no-i18n>{text(workspace.blocker)}</p>}
          {!!result.excerpt && <p>{t("Workspace-reported result")} · <span data-no-i18n>{text(result.excerpt)}</span></p>}
          {!!result.id && <ResultSourceLink goal={goal} source={result} originalReport />}
        </li>;
      })}
    </ul>}
    <AcceptanceReport source={{ kind: "progress", goal, objective }} />
  </ConversationMessage>;
}

export function DeliveryReceipt({
  goal,
  receipt,
  current,
}: {
  goal: string;
  receipt: RecordValue;
  current: boolean;
}) {
  const t = useTranslation();
  const published = text(receipt.published_at);
  const [expanded, setExpanded] = useState<boolean>();
  const open = expanded ?? current;
  const details = useId();
  const reporting = record(receipt.reporting);
  const decision = record(receipt.synthesis);
  const summary = decision.status === "verified" ? text(decision.summary) : "";
  const nextSteps = decision.status === "verified" && Array.isArray(decision.next_steps)
    ? [...new Set(decision.next_steps.map(step => text(step)).filter(Boolean))] : [];
  const skipped = number(receipt.unverified_optional_count);
  const notes: string[] = Array.isArray(reporting.notes) ? reporting.notes : [];
  return (
    <ConversationMessage as="section" author="assistant" className="hyper-delivery-receipt" data-current={current}
      data-message-id={`delivery-${text(receipt.id)}`}
      aria-label={t(current ? "Objective delivered" : "Previously delivered")}
      footer={<CoordinatorSignature instant={published} />}>
      <header>
        <Glyph name={current ? "check" : "history"} size={15} />
        <strong>
          {t(current ? "Objective delivered" : "Previously delivered")}
        </strong>
      </header>
      {(summary || nextSteps.length > 0) && <div className="markdown-body hyper-reply-excerpt" data-no-i18n>
        {summary && <p>{summary}</p>}
        {nextSteps.length > 0 && <ul>{nextSteps.map(step => <li key={step}>{step}</li>)}</ul>}
      </div>}
      <button type="button" className="text-button hyper-delivery-toggle"
        aria-expanded={open} aria-controls={details} onClick={() => setExpanded(!open)}>
        <Glyph name={open ? "caret" : "chevron"} size={12} />
        {t("{count} verified outcomes").replace(
          "{count}",
          String(number(receipt.outcome_count)),
        )}
        {skipped > 0 && <> · {t("{count} optional not delivered").replace("{count}", String(skipped))}</>}
      </button>
      <div id={details}>
        {open && <DeliveryOutcomes goal={goal} receipt={text(receipt.id)} reporting={reporting}
          presentedSummary={summary} />}
      </div>
      {notes.map(note => <p className="hyper-report-note" key={note}>
        <strong>{t("Report note")}</strong> <span data-no-i18n>{note}</span>
      </p>)}
      <AcceptanceReport source={{ kind: "delivery", goal, receipt, current }} />
      {records(receipt.joint_reports).length > 0 && <details className="hyper-report-originals">
        <summary>{t("Technical details")}</summary>
        {records(receipt.joint_reports).map(report => <OriginalReportFile key={text(report.artifact_id)}
          artifact={text(report.artifact_id)} process={text(report.process_id)} />)}
      </details>}
    </ConversationMessage>
  );
}

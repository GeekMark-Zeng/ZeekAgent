import { useTranslation } from "../../i18n";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { CoordinatorReply } from "./CoordinationTranscript";
import { briefWorkspaceSummary, WorkspaceSessionLinks } from "./WorkspaceSummary";

const previousRollupSuffix = "The versioned workspace findings and verification evidence are attached below.";

export function UnacceptedDelivery({ objective }: { objective: RecordValue }) {
  const t = useTranslation();
  const decision = record(objective.synthesis);
  const workspaces = records(decision.workspace_assessments);
  const blocker = workspaces.find(workspace => text(workspace.blocker))?.blocker;
  const summary = briefWorkspaceSummary(decision.summary || blocker);
  return (
    <CoordinatorReply id={`unaccepted-${text(objective.id)}`}>
      <header className="hyper-reply-status" data-tone="attention">
        <Glyph name="warning" size={15} /> <strong>{t("Delivery did not pass acceptance")}</strong>
      </header>
      {summary ? <p className="hyper-reply-excerpt" data-no-i18n>{summary}</p>
        : <p className="hyper-reply-excerpt">
          {t("Workspace execution has finished. Required evidence is incomplete, so this delivery is not accepted.")}
        </p>}
      <WorkspaceSessionLinks sources={workspaces.map(workspace => record(workspace.result))} />
    </CoordinatorReply>
  );
}

export function DeliveryReceipt({ receipt, current, completion }: {
  receipt: RecordValue;
  current: boolean;
  completion?: RecordValue;
}) {
  const t = useTranslation();
  const ownDecision = record(receipt.synthesis);
  const decision = !ownDecision.status && receipt.id && receipt.id === completion?.id
    ? record(completion.synthesis) : ownDecision;
  const original = decision.status === "verified" ? text(decision.summary) : "";
  const count = original.endsWith(previousRollupSuffix)
    ? /^Formal acceptance is complete for (\d+) workspaces\./.exec(original)?.[1] : undefined;
  const summary = count
    ? t(count === "1" ? "Work is complete in one workspace." : "Work is complete in {count} workspaces.")
      .replace("{count}", count)
    : briefWorkspaceSummary(original);
  const sources = records(decision.citations).map(citation => record(citation.source));
  const skipped = number(receipt.unverified_optional_count);
  return (
    <CoordinatorReply id={`delivery-${text(receipt.id)}`} instant={text(receipt.published_at)}>
      <header className="hyper-reply-status" data-tone={current ? "success" : undefined}>
        <Glyph name={current ? "check" : "history"} size={15} />
        <strong>{t(current ? "Objective delivered" : "Previously delivered")}</strong>
      </header>
      {summary && <p className="hyper-reply-excerpt" data-no-i18n>{summary}</p>}
      {skipped > 0 && <small className="hyper-muted">
        {t("{count} optional not delivered").replace("{count}", String(skipped))}
      </small>}
      <WorkspaceSessionLinks sources={sources} />
    </CoordinatorReply>
  );
}

import { useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { MarkdownMessage } from "../../MarkdownMessage";
import { number, record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { CoordinatorReply } from "./CoordinationTranscript";
import { useTranscriptHistory } from "./use-transcript-history";
import { briefWorkspaceSummary, WorkspaceSessionLinks } from "./WorkspaceSummary";
import { WorkspaceReplyContent } from "./WorkspaceReplyContent";

const previousRollupSuffix = "The versioned workspace findings and verification evidence are attached below.";

export function UnacceptedDelivery({ objective }: { objective: RecordValue }) {
  const t = useTranslation();
  const decision = record(objective.synthesis);
  const workspaces = records(decision.workspace_assessments);
  const summary = briefWorkspaceSummary(decision.summary);
  const gaps = new Map<string, RecordValue[]>();
  for (const workspace of workspaces) {
    if (workspace.status === "completed") continue;
    // Failures may follow a repair. The last review can describe a previous copy.
    const reason = workspace.status === "failed" || workspace.status === "cancelled"
      ? t("Execution stopped before verification could finish.")
      : workspace.blocker === "Some observations lack a complete verification scenario and matching assertions."
        ? t("Some observations lack a complete verification scenario and matching assertions.")
        : briefWorkspaceSummary(workspace.blocker);
    if (reason) gaps.set(reason, [...(gaps.get(reason) ?? []), record(workspace.result)]);
  }
  return (
    <CoordinatorReply id={`unaccepted-${text(objective.id)}`} sentAt={text(objective.updated_at)}>
      <header className="hyper-reply-status" data-tone="attention">
        <Glyph name="warning" size={15} /> <strong>{t("Delivery did not pass acceptance")}</strong>
      </header>
      {!summary && gaps.size ? [...gaps].map(([reason, sources]) => <section key={reason}>
        <p className="hyper-reply-excerpt" data-no-i18n>{reason}</p>
        <WorkspaceSessionLinks sources={sources} />
      </section>) : <>
        {summary ? <p className="hyper-reply-excerpt" data-no-i18n>{summary}</p>
          : <p className="hyper-reply-excerpt">
            {t("Workspace execution has finished. Required evidence is incomplete, so this delivery is not accepted.")}
          </p>}
        <WorkspaceSessionLinks sources={workspaces.map(workspace => record(workspace.result))} />
      </>}
    </CoordinatorReply>
  );
}

function ReceiptWorkspaces({ id, epoch }: { id: string; epoch: string }) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const page = useTranscriptHistory("listHyperNotificationSources", {
    path: { notification_id: id }, query: { limit: 200 },
  }, open, epoch);
  const links = page.rows.filter(item => item.state === "recorded").map(item => record(item.source))
    .filter(source => source.kind === "message" && source.workspace_id && source.session_id);
  return <>
    <button type="button" className="text-button hyper-reply-link" aria-expanded={open}
      onClick={() => setOpen(!open)}>
      <Glyph name={open ? "caret" : "chevron"} size={12} />{t("Workspace conversations")}
    </button>
    {open && (page.error ? <button type="button" className="text-button"
      onClick={() => void page.reload().catch(() => {})}>{t("Retry")}</button>
      : !page.loaded ? <small role="status">{t("Loading…")}</small>
        : !links.length && !page.hasOlder ? <small role="status">{t("Source unavailable")}</small>
          : <WorkspaceSessionLinks sources={links} />)}
    {open && !page.error && page.hasOlder && <button type="button" className="text-button"
      disabled={page.loadingOlder} onClick={() => void page.loadOlder()}>
      {t(page.olderError ? "Retry" : page.loadingOlder ? "Loading…" : "Load more workspaces")}
    </button>}
  </>;
}

function Conclusion({ original, summary, next }: { original: string; summary: string; next: unknown }) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const steps = Array.isArray(next) ? next.map(step => text(step).trim()).filter(Boolean) : [];
  const expandable = !!steps.length || original.trim() !== summary;
  const lead = steps.length ? summary.match(/^.{12,}?(?:[\u3002\uff01\uff1f]|[.!?](?=\s|$))/u)?.[0] : "";
  return <>
    {open && expandable ? <div className="hyper-decision" data-no-i18n>
      <MarkdownMessage text={original} />
      {!!steps.length && <>
        <strong>{t("Suggested next steps")}</strong>
        <ol>{steps.map((step, i) => <li key={i}><MarkdownMessage text={step} /></li>)}</ol>
      </>}
    </div> : <>
      <p className="hyper-reply-excerpt" data-no-i18n>{lead || summary}</p>
      {!!steps.length && <p className="hyper-next-action" data-no-i18n>
        <Glyph name="right" size={14} /> {briefWorkspaceSummary(steps[0], 132)}
      </p>}
    </>}
    {expandable && <button type="button" className="text-button hyper-reply-link"
      aria-expanded={open} onClick={() => setOpen(!open)}>
      <Glyph name={open ? "caret" : "chevron"} size={12} />
      {t(open ? "Collapse conclusion" : "Show full conclusion")}
    </button>}
  </>;
}

export function DeliveryReceipt({ receipt, current, completion, lookupEpoch, conversational = false, links = [] }: {
  receipt: RecordValue;
  current: boolean;
  completion?: RecordValue;
  lookupEpoch?: string;
  conversational?: boolean;
  links?: RecordValue[];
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
  // A single workspace can complete directly, without a separate coordinator synthesis.
  const previews = records(receipt.stage_previews);
  const candidate = previews[0];
  const soleReply = current && !decision.status && !sources.length && receipt.source_count === 1 &&
    previews.length === 1 && candidate.kind === "message" && candidate.session_id && candidate.workspace_id &&
    candidate.id && candidate.version && candidate.digest ? candidate : undefined;
  const skipped = number(receipt.unverified_optional_count);
  const workspaces = [...sources, ...(soleReply ? [soleReply] : []), ...links];
  const direct = conversational && current;
  return (
    <CoordinatorReply id={`delivery-${text(receipt.id)}`} sentAt={text(receipt.published_at)}>
      {!direct && <header className="hyper-reply-status" data-tone={current ? "success" : undefined}>
        <Glyph name={current ? "check" : "history"} size={15} />
        <strong>{t(current ? "Objective delivered" : "Previously delivered")}</strong>
      </header>}
      {direct && !summary && !soleReply && <p className="hyper-reply-excerpt">
        {t("I've finished the work.")}
      </p>}
      {summary && <Conclusion key={text(receipt.id)} original={count ? summary : original}
        summary={summary} next={decision.next_steps} />}
      {soleReply && <WorkspaceReplyContent source={soleReply} brief textOnly
        fallback={direct ? t("I've finished the work.") : undefined} />}
      {skipped > 0 && <small className="hyper-muted">
        {t("{count} optional not delivered").replace("{count}", String(skipped))}
      </small>}
      {lookupEpoch && receipt.id && !workspaces.some(source => source.session_id && source.workspace_id)
        ? <ReceiptWorkspaces id={text(receipt.id)} epoch={lookupEpoch} />
        : <WorkspaceSessionLinks sources={workspaces} />}
    </CoordinatorReply>
  );
}

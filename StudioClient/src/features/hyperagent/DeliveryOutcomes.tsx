import { useTranslation } from "../../i18n";
import { number, record, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { DeliveryCard, verifiedOutcome } from "./DeliveryCards";
import { ResultSourceLink } from "./WorkspaceReports";
import { synthesisSources } from "./synthesis-status";
import { evidenceReply, peerEvidence } from "./workspace-evidence";

const reportFields: Record<string, string> = {
  outcomes: "Verified outcomes",
  versions: "Source versions",
  verification: "Verification evidence",
  limitations: "Known limitations",
};

export function ReportingAcknowledgment({ request }: { request: RecordValue }) {
  const t = useTranslation();
  const fields = Array.isArray(request.fields) ? request.fields : [];
  return (
    <div className="hyper-report-ack">
      <Glyph name="check" size={14} />
      <strong>{t("Final report instructions saved")}</strong>
      {fields.map(field => reportFields[field] && <small key={field}>{t(reportFields[field])}</small>)}
    </div>
  );
}

export function DeliveryOutcomes({ goal, receipt, reporting, presentedSummary }: {
  goal: string;
  receipt: string;
  reporting: RecordValue;
  presentedSummary: string;
}) {
  const page = useCoordinationPage("listHyperDeliveryOutcomes", { limit: 5 }, {
    objective_id: goal, delivery_id: receipt,
  });
  const t = useTranslation();
  const fields = Array.isArray(reporting.fields) ? reporting.fields : [];
  return (
    <>
      <PageMessage page={page} empty="No delivery requirements." />
      <ol className="hyper-delivery-list">
        {page.rows.map(item => {
          const state = text(item.state);
          const verified = verifiedOutcome(state);
          const source = record(item.reply), file = record(item.file_version);
          const snapshot = text(item.snapshot_digest), summary = text(item.verification_summary);
          const coordinator = state === "coordinator_verified";
          const decision = record(item.synthesis);
          const conclusion = text(decision.summary);
          const replyInHeader = verified && !coordinator && !!source.id && source.kind === "delivery";
          const peers = peerEvidence(item);
          return (
            <DeliveryCard key={text(item.id)} requirement={text(item.requirement)} state={state}
              optional={item.required === false} origin={
                coordinator ? <span className="hyper-receipt-origin">
                  <Glyph name="tower" size={14} />{t("Coordinator decision · HyperAgent")}
                </span> : replyInHeader ? <ResultSourceLink goal={goal} source={source} showWorkspace /> : null
              }>
              {verified && <>
                {peers.length > 0 && <div className="hyper-delivery-links">
                  {peers.map(proof => <ResultSourceLink key={text(proof.task_id)} goal={goal}
                    source={evidenceReply(proof)} showWorkspace />)}
                </div>}
                {coordinator && <>
                  {conclusion && conclusion !== presentedSummary &&
                    <p className="hyper-delivery-finding" data-no-i18n>{conclusion}</p>}
                  <div className="hyper-delivery-links">
                    {synthesisSources(decision).map(({ source: result }) => (
                      <div key={JSON.stringify([result.task_id, result.id, result.version, result.digest])}>
                        <ResultSourceLink goal={goal} source={result} showWorkspace originalReport />
                      </div>
                    ))}
                  </div>
                </>}
                {summary && summary !== presentedSummary && (
                  <p className="hyper-delivery-finding" data-no-i18n>{summary}</p>
                )}
                {!summary && fields.includes("limitations") && (
                  <p>{t("No verification commentary was recorded for this version.")}</p>
                )}
                {!!source.id && !replyInHeader && <ResultSourceLink goal={goal} source={source} showWorkspace />}
                {(!!source.id || !!snapshot || !!file.path) && <details className="hyper-delivery-versions"
                  open={fields.includes("versions")}>
                  <summary>{t("Source versions")}</summary>
                  <div>
                    {!!source.id && <span>
                      {t("Reply v{version}").replace("{version}", String(number(source.version)))}
                    </span>}
                    {snapshot && <span title={snapshot}>
                      {t("Snapshot {digest}").replace("{digest}", snapshot.slice(0, 12))}
                    </span>}
                    {!!file.path && <span title={text(file.digest)}>
                      <Glyph name="file" size={12} /> <span data-no-i18n>{text(file.path)}</span>
                      {" "}{t("File v{version}").replace("{version}", String(number(file.publication_version)))}
                    </span>}
                  </div>
                </details>}
              </>}
            </DeliveryCard>
          );
        })}
      </ol>
      <Pager page={page} />
    </>
  );
}

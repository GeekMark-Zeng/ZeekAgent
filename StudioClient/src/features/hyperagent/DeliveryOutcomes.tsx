import { useTranslation } from "../../i18n";
import { number, record, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { RequirementText } from "./RequirementText";
import { ResultSourceLink } from "./WorkspaceReports";
import { requirementLabels } from "./acceptance-markdown";
import { synthesisSources } from "./synthesis-status";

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

export function DeliveryOutcomes({ goal, receipt, reporting }: {
  goal: string;
  receipt: string;
  reporting: RecordValue;
}) {
  const page = useCoordinationPage("listHyperDeliveryOutcomes", { limit: 5 }, {
    objective_id: goal, delivery_id: receipt,
  });
  const t = useTranslation();
  const includeLimits = Array.isArray(reporting.fields) && reporting.fields.includes("limitations");
  return (
    <>
      <PageMessage page={page} empty="No delivery requirements." />
      <ol className="hyper-final-outcomes">
        {page.rows.map(item => {
          const state = text(item.state);
          const verified = state === "local_verified" || state === "joint_verified" || state === "coordinator_verified";
          const status = t(requirementLabels[state] ?? "Source unavailable");
          const source = record(item.reply), file = record(item.file_version);
          const snapshot = text(item.snapshot_digest), summary = text(item.verification_summary);
          return (
            <li key={text(item.id)}>
              <div className="hyper-outcome-line">
                <RequirementText value={text(item.requirement)} />
                <small data-verified={verified}>
                  {item.required === false ? t("Optional · {status}").replace("{status}", status) : status}
                </small>
              </div>
              {verified && <>
                {state === "coordinator_verified" && <>
                  <strong>{t("Coordinator decision · HyperAgent")}</strong>
                  <p data-no-i18n>{text(record(item.synthesis).summary)}</p>
                  {synthesisSources(record(item.synthesis)).map(({ source: result }) =>
                    <ResultSourceLink key={text(result.id)} goal={goal} source={result}
                      showWorkspace originalReport />)}
                </>}
                {summary ? <p data-no-i18n>{summary}</p> : includeLimits &&
                  <p>{t("No verification commentary was recorded for this version.")}</p>}
                <div className="hyper-outcome-sources">
                  {!!source.id && <>
                    <ResultSourceLink goal={goal} source={source} showWorkspace />
                    <small>{t("Reply v{version}").replace("{version}", String(number(source.version)))}</small>
                  </>}
                  {snapshot && <small title={snapshot}>
                    {t("Snapshot {digest}").replace("{digest}", snapshot.slice(0, 12))}
                  </small>}
                  {!!file.path && <span title={text(file.digest)}>
                    <Glyph name="file" size={12} /> <span data-no-i18n>{text(file.path)}</span>
                    {" "}{t("File v{version}").replace("{version}", String(number(file.publication_version)))}
                  </span>}
                </div>
              </>}
            </li>
          );
        })}
      </ol>
      <Pager page={page} />
    </>
  );
}

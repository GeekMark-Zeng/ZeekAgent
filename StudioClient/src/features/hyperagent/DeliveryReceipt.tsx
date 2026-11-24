import { useId, useState } from "react";
import { downloadFile } from "../../bridge/channel-client";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { CoordinatorSignature } from "./CoordinationTranscript";
import { DeliveryOutcomes } from "./DeliveryOutcomes";

export function ReportDownload({
  artifact,
  process,
}: {
  artifact: string;
  process: string;
}) {
  const t = useTranslation();
  const { notice } = useClient();
  const label = t("Download verification report");
  return (
    <button
      type="button"
      className="text-button"
      aria-label={label}
      onClick={() =>
        void downloadFile(artifact, `verification-${process}.json`).catch(
          (error) => notice(String(error.message || error)),
        )
      }
    >
      <Glyph name="download" size={13} /> {label}
    </button>
  );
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
  const skipped = number(receipt.unverified_optional_count);
  const notes: string[] = Array.isArray(reporting.notes) ? reporting.notes : [];
  return (
    <section className="hyper-delivery-receipt" data-current={current}>
      <header>
        <Glyph name={current ? "check" : "history"} size={15} />
        <strong>
          {t(current ? "Objective delivered" : "Previously delivered")}
        </strong>
      </header>
      <button type="button" className="text-button hyper-delivery-toggle"
        aria-expanded={open} aria-controls={details} onClick={() => setExpanded(!open)}>
        <Glyph name={open ? "caret" : "chevron"} size={12} />
        {t("{count} verified outcomes").replace(
          "{count}",
          String(number(receipt.outcome_count)),
        )}
        {skipped > 0 && <> · {t("{count} optional not delivered").replace("{count}", String(skipped))}</>}
      </button>
      <div id={details}>{open && <DeliveryOutcomes goal={goal} receipt={text(receipt.id)} reporting={reporting} />}</div>
      {notes.map(note => <p className="hyper-report-note" key={note}>
        <strong>{t("Report note")}</strong> <span data-no-i18n>{note}</span>
      </p>)}
      {records(receipt.joint_reports).map((report) => (
        <ReportDownload
          key={text(report.artifact_id)}
          artifact={text(report.artifact_id)}
          process={text(report.process_id)}
        />
      ))}
      <CoordinatorSignature instant={published} />
    </section>
  );
}

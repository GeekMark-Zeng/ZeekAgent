import { useState } from "react";
import { useTranslation } from "../../i18n";
import { number, record, records as recordList, text, type RecordValue } from "../../state/records";
import { Button } from "../../ui";
import { CoordinationBasis } from "./CoordinationContext";
import { PlanReceipt } from "./PlanReceipt";
import { AddressedDeliveries, InquiryResponse } from "./WorkspaceReports";
import { useTranscriptHistory } from "./use-transcript-history";

export function ObjectiveRecords({ goal, epoch, continueFrom }: {
  goal: string; epoch: string; continueFrom: (source: RecordValue) => void;
}) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const records = useTranscriptHistory("listHyperObjectiveInputs", {
    path: { objective_id: goal }, query: { plan_view: "summary", limit: 30 },
  }, open && !!goal, epoch);
  const rows = records.rows.filter(row => record(row.planning).status || row.inquiry || recordList(row.deliveries).length);
  return <details className="hyper-activity-tools" open={open} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>{t("Decision records")}</summary>
    {open && <div className="hyper-activity-decisions">
      {records.loading && <p role="status">{t("Loading…")}</p>}
      {records.error && <p role="alert">{records.error.message}</p>}
      {records.loaded && !records.error && !rows.length && <p>{t("No decision records.")}</p>}
      {rows.map(row => {
        const input = text(row.id);
        const plan = record(row.planning);
        const inquiry = record(row.inquiry);
        const deliveries = recordList(row.deliveries);
        return <article key={input}>
          <p data-no-i18n>{text(row.text)}</p>
          {plan.status ? <>
            <PlanReceipt receipt={plan} goal={goal} input={input} revision={number(row.input_revision)} />
            {!!plan.job_id && <CoordinationBasis goal={goal} decision={input} fallback={plan.fallback} />}
          </> : null}
          {inquiry.kind ? <InquiryResponse goal={goal} inquiry={inquiry} onContinue={continueFrom} /> : null}
          {deliveries.length > 0 && <AddressedDeliveries goal={goal} rows={deliveries} />}
        </article>;
      })}
      {records.olderError && <p role="alert">{records.olderError}</p>}
      {records.hasOlder && <Button type="button" disabled={records.loadingOlder}
        onClick={() => void records.loadOlder()}>{t("Load older messages")}</Button>}
    </div>}
  </details>;
}

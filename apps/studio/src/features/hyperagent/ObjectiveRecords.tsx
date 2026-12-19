import { Fragment, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { usePreferences } from "../../preferences";
import { useQuery } from "../../state/queries";
import { number, record, records as recordList, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import { CoordinationBasis } from "./CoordinationContext";
import { DeliveryReceipt } from "./DeliveryReceipt";
import { PlanReceipt } from "./PlanReceipt";
import { WorkspaceTargets } from "./WorkspaceTargets";
import { AddressedDeliveries, InquiryResponse } from "./WorkspaceReports";
import { useTranscriptHistory } from "./use-transcript-history";

export function ObjectiveRecords({ objective, epoch, continueFrom }: {
  objective: RecordValue; epoch: string; continueFrom: (source: RecordValue) => void;
}) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const goal = text(objective.id);
  const completion = record(objective.completion);
  const planning = record(objective.planning);
  const revision = number(planning.input_revision, number(objective.input_revision));
  const [open, setOpen] = useState(false);
  const records = useTranscriptHistory("listHyperObjectiveInputs", {
    path: { objective_id: goal }, query: { plan_view: "summary", limit: 30 },
  }, open && !!goal, epoch);
  // Share the current assignment page with Activity. Do not fetch one plan per historical input.
  const targets = useQuery("listHyperTargetResolutions", {
    path: { objective_id: goal }, query: { input_revision: revision, limit: 20 },
  }, open && !!revision && planning.status === "proposed");
  const rows = records.rows.filter(row => record(row.planning).status || row.inquiry ||
    recordList(row.deliveries).length || recordList(row.completions).length);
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
        const assigned = row.input_revision === revision && planning.status === "proposed" && !targets.error
          ? targets.rows.filter(target => target.objective_id === goal && target.input_revision === revision &&
            target.source_input_id === input)
          : [];
        return <article key={input}>
          <p data-no-i18n>{text(row.text)}</p>
          {plan.status ? <>
            <PlanReceipt receipt={plan} goal={goal} input={input} revision={number(row.input_revision)}
              targets={assigned} partial={!!targets.row.next_cursor} handoffs={row.file_handoffs}>
              {assigned.length > 0 ? <WorkspaceTargets rows={assigned} enabled={false} /> : null}
            </PlanReceipt>
            {!!plan.job_id && <CoordinationBasis goal={goal} decision={input} fallback={plan.fallback} />}
          </> : null}
          {inquiry.kind ? <InquiryResponse goal={goal} inquiry={inquiry} onContinue={continueFrom} /> : null}
          {deliveries.length > 0 && <AddressedDeliveries goal={goal} rows={deliveries} />}
          {recordList(row.completions).map(receipt => {
            if (!receipt.id || receipt.input_revision !== row.input_revision) return null;
            const instant = text(receipt.published_at);
            const published = new Date(instant);
            const current = receipt.id === completion.id && completion.input_revision === row.input_revision;
            return <Fragment key={text(receipt.id)}>
              {Number.isFinite(published.getTime()) && <time className="hyper-chat-time" dateTime={instant}>
                {published.toLocaleString(preferences.language, { dateStyle: "short", timeStyle: "short" })}
              </time>}
              <DeliveryReceipt receipt={receipt} current={current} completion={current ? completion : undefined}
                lookupEpoch={epoch} />
            </Fragment>;
          })}
        </article>;
      })}
      {records.olderError && <p role="alert">{records.olderError}</p>}
      {records.hasOlder && <Button type="button" disabled={records.loadingOlder}
        onClick={() => void records.loadOlder()}>{t("Load older messages")}</Button>}
    </div>}
  </details>;
}

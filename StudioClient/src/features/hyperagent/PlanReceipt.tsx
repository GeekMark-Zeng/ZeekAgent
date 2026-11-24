import { useId, useState, type ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { useQuery } from "../../state/queries";
import { record, text, type RecordValue } from "../../state/records";
import { Button, Glyph } from "../../ui";
import { Pager } from "./CoordinationPage";

const planningReasons: Record<string, string> = {
  source_requirement_replaced: "The proposal assigns an outcome the user has already replaced.",
  native_recipient_unclear: "The proposed outcomes could not be matched to the tasks you named.",
  required_source_route_denied:
    "Earlier messages are restricted to their original model route.",
  coordination_memory_changed: "A coordination preference changed while the model was working.",
  coordination_source_changed: "The original instruction or its designated files changed.",
  dependency_cycle: "The proposed work contains a circular dependency.",
  dependency_target_missing:
    "A prerequisite refers to an outcome outside this plan.",
  duplicate_dependency: "The plan repeated the same prerequisite.",
  dependency_result_missing: "A prerequisite did not specify a deliverable.",
  invalid_planning_response: "The coordinator returned an incomplete plan.",
  coordination_history_window_full:
    "The required source excerpts together exceed this model's input window.",
  invalid_planning_excerpt:
    "The proposal cites text that could not be verified against the original messages.",
};

export function planStatus(value: string) {
  if (value === "queued") return "Awaiting coordination";
  if (value === "planning") return "Preparing a proposal";
  if (value === "blocked") return "Coordination needs attention";
  if (value === "proposed") return "Proposal ready";
  if (value === "superseded") return "Included in a later revision";
  return "";
}

function ProposalList({ proposals }: { proposals: unknown[] }) {
  const [page, setPage] = useState(0);
  const size = 20;
  const last = Math.max(0, Math.ceil(proposals.length / size) - 1);
  const visible = Math.min(page, last);
  const start = visible * size;
  return <div className="hyper-original-items">
    <ol start={start + 1}>
      {proposals.slice(start, start + size).map((value, offset) => {
        const row = record(value);
        return <li key={start + offset}>
          <span data-no-i18n>{text(row.outcome)}</span>
          {!!row.workspace_reference && <small>
            <Glyph name="folder" size={13} /><span data-no-i18n>{text(row.workspace_reference)}</span>
          </small>}
        </li>;
      })}
    </ol>
    {last > 0 && <div className="hyper-original-footer">
      <span data-no-i18n>{start + 1}–{Math.min(start + size, proposals.length)} / {proposals.length}</span>
      <Pager page={{
        number: visible + 1,
        previous: visible > 0 ? () => setPage(visible - 1) : undefined,
        next: visible < last ? () => setPage(visible + 1) : undefined,
      }} />
    </div>}
  </div>;
}

function OriginalPlan({ goal, input, revision, job }: {
  goal: string; input: string; revision: number; job: string;
}) {
  const t = useTranslation();
  const page = useQuery("listHyperObjectiveInputs", {
    path: { objective_id: goal }, query: { input_revision: revision, limit: 1, plan_view: "full" },
  });
  if (page.error) return <div role="alert">
    <p>{page.error.message}</p><Button icon="refresh" onClick={() => void page.reload().catch(() => {})}>Retry</Button>
  </div>;
  if (!page.loaded) return <p role="status">{t("Loading…")}</p>;
  const row = page.rows.find(item => item.id === input && item.input_revision === revision);
  const receipt = record(row?.planning);
  const proposals = record(receipt.plan).proposals;
  return receipt.job_id === job && Array.isArray(proposals) && proposals.length
    ? <ProposalList proposals={proposals} /> : <p>{t("Source unavailable")}</p>;
}

export function PlanReceipt({
  receipt,
  goal,
  input,
  revision,
  children,
}: {
  receipt: RecordValue;
  goal: string;
  input: string;
  revision: number;
  children?: ReactNode;
}) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const panel = useId();
  const plan = record(receipt.plan);
  const summary = text(receipt.summary) || text(plan.summary);
  const reason = text(receipt.reason);
  if (!summary && receipt.status !== "blocked") return children ?? null;
  const heading = t(summary ? "Proposed work" : "Coordination needs attention");
  return (
    <section className="hyper-plan" data-proposal={!!summary} aria-label={heading}>
      {summary && (
        <p className="hyper-plan-summary" data-no-i18n>
          {summary}
        </p>
      )}
      <div className={summary ? "hyper-plan-panel" : undefined}>
        <header>
          <Glyph name={summary ? "tower" : "warning"} size={16} />
          <strong>{heading}</strong>
          {!!summary && !Array.isArray(plan.proposals) && (
            <button
              type="button"
              className="hyper-original-toggle"
              aria-expanded={open}
              aria-controls={panel}
              onClick={() => setOpen(!open)}
            >
              <Glyph name="history" size={14} />
              {t("Original proposal")}
              <Glyph name={open ? "down" : "right"} size={12} />
            </button>
          )}
        </header>
        {summary ? (
          <>
            {!open && children}
            {Array.isArray(plan.proposals) ? (
              children == null && <ProposalList proposals={plan.proposals} />
            ) : (
              <div id={panel} hidden={!open}>
                {open && (
                  <OriginalPlan goal={goal} input={input} revision={revision} job={text(receipt.job_id)} />
                )}
              </div>
            )}
          </>
        ) : (
          <p>
            {t(planningReasons[reason] || "Check the coordination model and its provider.")}
            {reason && <small data-no-i18n>{reason}</small>}
          </p>
        )}
      </div>
    </section>
  );
}

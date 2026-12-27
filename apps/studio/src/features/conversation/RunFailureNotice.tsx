import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { incompleteResponse } from "../../../../../packages/client-core/conversation/execution-presentation";
import { CheckpointActions } from "./CheckpointActions";

export function ReviewOutcome({ run }: { run: RecordValue }) {
  const t = useTranslation();
  const outcome = incompleteResponse(run);
  if (!outcome) return null;
  const summary = outcome === "failed"
    ? "Verification found unresolved defects."
    : "Verification did not establish all requirements.";
  const reason = text(run.reason);
  const phase = records(run.phases).filter(
    item => item.generation === run.generation && item.phase === "verify",
  ).at(-1);
  const acceptance = record(record(record(phase?.details).reports).acceptance);
  const report = record(acceptance.report);
  const items = report.status === outcome ? records(report.acceptance_items) : [];
  const passed = items.filter(item => item.status === "passed").length;
  const unresolved = items.filter(item => item.status === outcome);
  const explanation = unresolved.length === 1 ? text(unresolved[0].evidence).trim() : "";
  const issues = new Set(items.flatMap(item =>
    item.status !== "passed" && Array.isArray(item.issues) ? item.issues : [],
  ));
  return (
    <details className="delivery-review">
      <summary title={t("Review and continue")}>
        <Glyph name="warning" size={14} />
        <span>{t(summary)}</span>
        {items.length > 0 && <span className="delivery-review-count">{t("Passed")} {passed}/{items.length}</span>}
        <Glyph name="chevron" size={13} />
      </summary>
      {explanation && explanation !== reason && explanation !== summary && (
        <p className="delivery-review-evidence" data-no-i18n>{explanation}</p>
      )}
      {issues.has("launch") && <p>{t("The checks need more recorded CLI launches.")}</p>}
      {issues.has("duplicate") && <p>{t("Separate requirements need distinct test assertions.")}</p>}
      {reason && reason !== summary && <p>{t(reason)}</p>}
      <CheckpointActions run={run} />
    </details>
  );
}

export function RunFailureNotice({ run }: { run: RecordValue }) {
  const t = useTranslation();
  if (incompleteResponse(run)) return null;
  const failedPhase = records(run.phases)
    .filter(
      (phase) =>
        phase.status === "failed" &&
        (!phase.generation || phase.generation === run.generation),
    )
    .at(-1);
  const budgetPaused =
    run.status === "paused" &&
    record(record(failedPhase?.details).diagnostic).code ===
      "graph_step_budget_exhausted";
  const paused = run.status === "paused";
  const cancelled = run.status === "cancelled";
  if (run.status !== "failed" && !paused && !cancelled) return null;
  // Prefer the current persisted status reason over an earlier failed phase.
  const reason =
    text(run.reason) || (cancelled ? "" : text(failedPhase?.reason));
  const capabilityFailure = reason.includes(
    "structured output or tool calling",
  );
  return (
    <Localized>
      <section
        className={`run-failure-notice${
          cancelled
            ? " run-cancelled-notice"
            : budgetPaused
              ? " run-budget-notice"
              : ""
        }`}
        role={cancelled ? "status" : "alert"}
      >
        <div className="run-failure-heading">
          <Glyph name={paused || cancelled ? "pause" : "warning"} size={18} />
          <strong>
            {cancelled ? "Run cancelled" : paused ? "Run paused" : "Run failed"}
          </strong>
        </div>
        {budgetPaused && !reason ? (
          <p>
            The execution step safeguard paused this run. Progress is saved.
            Review the latest actions and reconcile unknown results before
            continuing.
          </p>
        ) : reason ? (
          <p data-no-i18n>{t(reason)}</p>
        ) : cancelled ? (
          <p>
            The run is stopped. Saved progress is retained. Continue explicitly
            from its checkpoint when you are ready.
          </p>
        ) : paused ? (
          <p>
            The run is paused. Progress is saved. Check the trace for its cause.
          </p>
        ) : (
          <p>The run failed. Check the trace for execution details.</p>
        )}
        {capabilityFailure && (
          <p className="muted">
            Review model capabilities and the intent model in Settings, then
            send again.
          </p>
        )}
        <CheckpointActions run={run} />
      </section>
    </Localized>
  );
}

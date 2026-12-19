import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { CheckpointActions } from "./CheckpointActions";

export function RunFailureNotice({ run }: { run: RecordValue }) {
  const t = useTranslation();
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

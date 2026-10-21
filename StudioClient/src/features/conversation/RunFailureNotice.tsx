import { useClient } from "../../state/client-context";
import { record, records, text, type RecordValue } from "../../state/records";
import { Button, Glyph } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { CheckpointActions } from "./CheckpointActions";

export function RunFailureNotice({ run }: { run: RecordValue }) {
  const { openAction } = useClient();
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
        className={`run-failure-notice${budgetPaused ? " run-budget-notice" : ""}`}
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
            The run is paused. Progress is saved. Open the execution details to
            inspect the cause.
          </p>
        ) : (
          <p>
            The run failed. Open the failure details to inspect the execution
            attempts.
          </p>
        )}
        {capabilityFailure && (
          <p className="muted">
            Review model capabilities and the intent model in Settings, then
            send again.
          </p>
        )}
        <CheckpointActions run={run} />
        <Button
          icon="activity"
          iconOnly={false}
          onClick={() =>
            openAction({
              operation: "listAttempts",
              options: { path: { run_id: text(run.id) } },
            })
          }
        >
          {paused || cancelled
            ? "View execution details"
            : "View failure details"}
        </Button>
      </section>
    </Localized>
  );
}

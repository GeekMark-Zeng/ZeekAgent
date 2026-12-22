import { useTranslation } from "../../../../../packages/design-system/i18n";
import { record, records } from "../../../../../packages/client-core/records";
import { Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { useJobStatus } from "../shared/use-job-status";

export type ModelProbe = "sending" | "failed" | { jobId: string };

export function ModelTestButton({ probe, disabled, onTest, onOpenAdapter }: {
  probe?: ModelProbe;
  disabled: boolean;
  onTest: () => void;
  onOpenAdapter?: () => void;
}) {
  const t = useTranslation();
  const id = typeof probe === "object" ? probe.jobId : "";
  const { job, status, settled } = useJobStatus(id);
  const result = record(job.row.result);
  const refresh = !!id && !settled && !!job.error;
  const running = probe === "sending" || (!!id && !settled && !refresh);
  const available = status === "succeeded" && result.valid === true;
  const unavailableAdapter = onOpenAdapter && status === "succeeded" && result.valid === false &&
    records(result.diagnostics).some(item => item.code === "model_capability_unsupported" || item.code === "dependency_unavailable" && (
      record(item.details).reason === "sdk_runtime_not_installed" ||
      item.message === "Install the locked SDK runtime before use."
    ));
  const state = !probe ? "idle" : running ? "running" : refresh ? "refresh" :
    status === "cancelled" ? "cancelled" : available ? "passed" : "failed";
  const label = {
    idle: t("Test this model"), running: t("Testing…"), refresh: t("Refresh"),
    cancelled: t("Cancelled"), passed: t("Available"), failed: t("Unavailable"),
  }[state];
  return (
    <div className="model-probe">
      {unavailableAdapter && <IconButton icon="settings" label="Open adapter settings" onClick={onOpenAdapter} />}
      <button
        type="button"
        className="model-probe-action"
        data-state={state}
        disabled={disabled || running}
        aria-busy={running}
        data-tooltip={probe && !running && !refresh ? t("Test again") : undefined}
        onClick={refresh ? () => void job.reload().catch(() => {}) : onTest}
      >
        {running ? <span className="probe-spinner" aria-hidden="true" /> :
          <Glyph name={state === "idle" ? "activity" : state === "passed" ? "success" :
            state === "failed" ? "warning" : "refresh"} size={16} />}
        <span aria-live="polite">{label}</span>
      </button>
    </div>
  );
}

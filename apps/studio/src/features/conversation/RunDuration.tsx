import { useTranslation } from "../../../../../packages/design-system/i18n";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";

export function formatRuntime(milliseconds: number) {
  const total = Math.max(0, Math.floor(milliseconds / 1000));
  const seconds = total % 60;
  const minutes = Math.floor(total / 60) % 60;
  const hours = Math.floor(total / 3600);
  if (hours)
    return `${hours}h ${String(minutes).padStart(2, "0")}m ${String(seconds).padStart(2, "0")}s`;
  if (minutes) return `${minutes}m ${String(seconds).padStart(2, "0")}s`;
  return `${seconds}s`;
}

export function RunCompletion({ run }: { run: RecordValue }) {
  const t = useTranslation();
  if (
    !["succeeded", "failed", "cancelled"].includes(text(run.status)) ||
    typeof run.elapsed_ms !== "number"
  )
    return null;
  const label =
    run.status === "succeeded"
      ? "Completed"
      : run.status === "cancelled"
        ? "Cancelled"
        : "Failed";
  return (
    <div className="run-completion" aria-label={t("Completed runtime")}>
      <span>{t(label)}</span>
      <span aria-hidden="true">·</span>
      <span>{t("Active runtime")}</span>
      <span data-no-i18n>
        {formatRuntime(number(run.prior_elapsed_ms) + number(run.elapsed_ms))}
      </span>
    </div>
  );
}

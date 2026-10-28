import { useEffect, useState } from "react";
import { useTranslation } from "../../i18n";
import { number, text, type RecordValue } from "../../state/records";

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

export function RunDuration({
  run,
  ticking = false,
}: {
  run: RecordValue;
  ticking?: boolean;
}) {
  const t = useTranslation();
  const elapsed = number(run.prior_elapsed_ms) + number(run.elapsed_ms);
  const [additional, setAdditional] = useState(0);
  useEffect(() => {
    setAdditional(0);
    if (!ticking) return;
    const started = performance.now();
    const timer = window.setInterval(
      () => setAdditional(performance.now() - started),
      1000,
    );
    return () => window.clearInterval(timer);
  }, [run.id, elapsed, ticking]);
  if (typeof run.elapsed_ms !== "number") return null;
  return (
    <span
      className="run-duration"
      aria-label={t("Active runtime")}
      aria-live="off"
      data-no-i18n
    >
      {formatRuntime(elapsed + (ticking ? additional : 0))}
    </span>
  );
}

export function QueueDuration({
  run,
  ticking,
}: {
  run: RecordValue;
  ticking: boolean;
}) {
  const t = useTranslation();
  const queuedAt = [run.updated_at, run.created_at]
    .map((value) => Date.parse(text(value)))
    .find(Number.isFinite);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    setNow(Date.now());
    if (!ticking || queuedAt === undefined) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [run.id, queuedAt, ticking]);
  if (queuedAt === undefined) return null;
  return (
    <span
      className="run-duration"
      aria-label={t("Queue wait time")}
      aria-live="off"
      data-no-i18n
    >
      {formatRuntime(now - queuedAt)}
    </span>
  );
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

import { useEffect } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { record } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import type { ContextStatusView } from "./ContextStatus";

const terminal = new Set(["succeeded", "failed", "cancelled"]);

export function OutputRateStatus({ view }: { view?: ContextStatusView }) {
  const { api, connected, endpoint, selectedSessionId } = useClient();
  const t = useTranslation();
  const current =
    view?.endpoint === endpoint && view.sessionId === selectedSessionId
      ? view
      : undefined;
  const runId =
    current?.isMain === false && !current.invocationId
      ? ""
      : current?.runId || "";
  const invocationId = current?.isMain === false ? current.invocationId : "";
  const query = useQuery(
    "getRunOutputRate",
    {
      path: { run_id: runId },
      ...(invocationId ? { query: { invocation_id: invocationId } } : {}),
    },
    false,
  );
  useEffect(() => {
    if (!connected || !runId) return;
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refresh = async () => {
      let finished = false;
      try {
        const result = record(
          await api.read(
            "getRunOutputRate",
            {
              path: { run_id: runId },
              ...(invocationId
                ? { query: { invocation_id: invocationId } }
                : {}),
            },
            true,
          ),
        );
        finished = result.mode === "average";
      } catch {
        // Query state reports unavailable telemetry without interrupting the task.
      } finally {
        if (!disposed && !finished)
          timer = setTimeout(() => void refresh(), 1000);
      }
    };
    void refresh();
    return () => {
      disposed = true;
      clearTimeout(timer);
    };
  }, [
    api,
    connected,
    runId,
    invocationId,
    current?.runStatus,
    current?.invocationStatus,
  ]);

  const row = query.row;
  const finished =
    terminal.has(current?.runStatus || "") ||
    (current?.isMain === false && terminal.has(current.invocationStatus));
  const stale =
    (row.mode === "realtime" &&
      (finished || Date.now() - Date.parse(String(row.sampled_at)) > 5000)) ||
    (row.mode === "average" && !!current?.runStatus && !finished);
  const rate = row.tokens_per_second;
  const available =
    !!runId &&
    (connected || row.mode === "average") &&
    query.loaded &&
    !query.error &&
    !stale &&
    typeof rate === "number" &&
    Number.isFinite(rate) &&
    rate >= 0;
  const value = available
    ? `${row.estimated ? "≈" : ""}${rate.toFixed(1)}`
    : "—";
  const mode = t(
    row.mode === "average" || finished
      ? "Average output rate"
      : "Live output rate",
  );
  const label = [mode, current?.agentName, `${value} tok/s`]
    .filter(Boolean)
    .join(" · ");
  const details = !available
    ? t("Output speed is unavailable until measurements are collected.")
    : row.mode === "average"
      ? t(
          "Task output tokens divided by model call time; tool and user waiting time is excluded.",
        )
      : t(
          "Estimated received output over the last 3 seconds, including streamed reasoning and tool arguments. Refreshed every second.",
        );
  return (
    <span
      className="output-rate-status"
      aria-label={label}
      data-tooltip={`${label}. ${details}`}
      aria-describedby="zeek-tooltip"
      tabIndex={0}
    >
      <Glyph name="activity" size={14} />
      {value} tok/s
    </span>
  );
}

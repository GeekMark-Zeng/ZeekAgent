import { useTranslation } from "../../i18n";
import {
  number,
  record,
  records,
  text,
  type RecordValue,
} from "../../state/records";

function duration(value: unknown): string {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0)
    return "—";
  if (value < 1000) return `${Math.round(value)} ms`;
  if (value < 60000) return `${(value / 1000).toFixed(1)} s`;
  return `${Math.floor(value / 60000)} m ${Math.floor((value % 60000) / 1000)} s`;
}

const names: Record<string, string> = {
  context: "Context assembly",
  intent: "Task intent",
  execute: "Implementation",
  verify: "Verification",
  fix: "Repair",
  response: "Final response",
};

function calls(value: unknown): string {
  return typeof value === "number" && Number.isFinite(value)
    ? String(value)
    : "—";
}

export function PhaseTimings({ run }: { run: RecordValue }) {
  const t = useTranslation();
  const phases = records(run.phases).filter(
    (phase) =>
      record(record(phase.details).timing).format === "zeek.phase-timing/1" &&
      number(phase.generation) === number(run.generation),
  );
  if (!phases.length) return null;
  return (
    <details className="phase-timings">
      <summary>{t("Stage timings")}</summary>
      <div className="phase-timings-table">
        <table>
          <thead>
            <tr>
              {[
                "Stage",
                "Wall time",
                "Model time / calls",
                "Tool time / calls",
                "Other / waiting",
              ].map((label) => (
                <th key={label}>{t(label)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {phases.map((phase) => {
              const timing = record(record(phase.details).timing);
              const measured = timing.start_observed === true;
              const current = ["running", "queued"].includes(text(run.status))
                ? "Running"
                : ["paused", "waiting_input", "waiting_approval"].includes(
                      text(run.status),
                    )
                  ? "Waiting"
                  : "Interrupted";
              return (
                <tr
                  key={`${phase.phase}:${phase.generation}:${phase.iteration}`}
                >
                  <th scope="row">
                    {t(names[text(phase.phase)] || text(phase.phase))}
                    {number(phase.iteration) > 0
                      ? ` ${number(phase.iteration) + (phase.phase === "fix" ? 0 : 1)}`
                      : ""}
                  </th>
                  <td>
                    {phase.status === "started"
                      ? t(current)
                      : measured
                        ? duration(timing.wall_ms)
                        : "—"}
                  </td>
                  <td>
                    {measured ? duration(timing.model_ms) : "—"} /{" "}
                    {measured ? calls(timing.model_calls) : "—"}
                  </td>
                  <td>
                    {measured ? duration(timing.tool_ms) : "—"} /{" "}
                    {measured ? calls(timing.tool_calls) : "—"}
                  </td>
                  <td>{measured ? duration(timing.unattributed_ms) : "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p>
        {t(
          "Parallel model and tool times overlap. Stages can overlap; do not add their durations. Other time includes waiting and unclassified work.",
        )}
      </p>
    </details>
  );
}

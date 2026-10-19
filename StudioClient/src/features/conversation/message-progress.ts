import { record, records, text, type RecordValue } from "../../state/records";

export type MessageProgress = { label: string; collapsed: boolean };

/** Use recorded phase timing, never completion words in model text. */
export function messageProgress(
  message: RecordValue,
  run?: RecordValue,
): MessageProgress | undefined {
  if (
    !run ||
    message.role !== "assistant" ||
    !run.turn_id ||
    message.turn_id !== run.turn_id
  )
    return;
  const blocks = records(message.content_blocks);
  if (
    blocks.some((block) =>
      ["tool_call", "tool_result"].includes(text(block.type)),
    ) ||
    ["failed", "superseded"].includes(text(message.status))
  )
    return;
  const phases = records(run.phases);
  if (
    run.status === "succeeded" &&
    !phases.some((p) => p.phase === "response") &&
    phases.some((p) => p.phase === "verify" && p.status === "skipped")
  )
    return;
  const created = Date.parse(text(message.created_at));
  if (!Number.isFinite(created)) return;
  const phase = phases
    .filter((p) => {
      const timing = record(record(p.details).timing);
      const start = Date.parse(text(timing.started_at));
      const end = Date.parse(text(timing.finished_at));
      return start <= created && (!Number.isFinite(end) || created <= end);
    })
    .sort(
      (a, b) =>
        Date.parse(text(record(record(b.details).timing).started_at)) -
        Date.parse(text(record(record(a.details).timing).started_at)),
    )[0];
  if (!phase) return;
  if (phase.phase === "response" && run.status !== "succeeded") {
    return { label: "Preparing the final response…", collapsed: false };
  }
  if (!["execute", "fix"].includes(text(phase.phase))) return;
  if (
    ["succeeded", "failed", "cancelled", "paused"].includes(text(run.status))
  ) {
    return {
      label:
        phase.phase === "fix"
          ? "Repair stage record."
          : "Implementation stage record.",
      collapsed: message.status === "completed",
    };
  }
  return {
    label:
      message.status === "streaming"
        ? "Work is in progress; independent verification is still pending."
        : phase.phase === "fix"
          ? "Repairs submitted; re-verification follows."
          : "Implementation submitted; verification follows.",
    collapsed: message.status === "completed",
  };
}

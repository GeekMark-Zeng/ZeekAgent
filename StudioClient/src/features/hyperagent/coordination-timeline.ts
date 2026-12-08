import { record, records, text, type RecordValue } from "../../state/records";
import { hasCoordinationUpdate } from "./CoordinationUpdates";
import type { NoticeFocus } from "./coordination-notices";

type TimelineReply = {
  kind: "turn" | "delivery" | "notice" | "progress";
  row: RecordValue;
  instant: number;
};
type TimelineEntry = TimelineReply | {
  kind: "input";
  row: RecordValue;
  instant: number;
  embeddedReceipts: RecordValue[];
};

const messageGap = 5 * 60 * 1000;

function objectiveReplyTime(row: RecordValue) {
  const plan = record(row.planning);
  const inquiry = record(row.inquiry);
  const actual = text(plan.responded_at) || text(inquiry.responded_at) || text(record(inquiry.snapshot).captured_at);
  if (actual) return actual;
  if (row.issuer_kind === "coordinator" || row.profile_edit || row.reporting ||
    records(row.setting_changes).length || records(row.workspace_registrations).length ||
    records(row.deliveries).length || records(row.file_handoffs).length) return text(row.created_at);
  return "";
}

export function transcriptDividers(timeline: TimelineEntry[]) {
  const dividers = new Map<string, string>();
  let last: Date | undefined;
  function message(id: string, instant: unknown) {
    const stamp = new Date(text(instant));
    if (!id || !Number.isFinite(stamp.getTime())) return;
    if (!last || Math.abs(stamp.getTime() - last.getTime()) >= messageGap || stamp.toDateString() !== last.toDateString())
      dividers.set(id, text(instant));
    last = stamp;
  }
  for (const entry of timeline) {
    const row = entry.row;
    const id = text(row.id);
    if (entry.kind === "input" || entry.kind === "turn") {
      if (row.issuer_kind !== "coordinator") message(id, row.created_at);
      message(`reply-${id}`, entry.kind === "input" ? objectiveReplyTime(row) : row.responded_at);
      if (entry.kind === "input")
        for (const receipt of entry.embeddedReceipts) message(`delivery-${text(receipt.id)}`, receipt.published_at);
    } else {
      message(`${entry.kind}-${id}`, entry.kind === "progress" ? row.created_at : row.published_at);
    }
  }
  return dividers;
}

function time(value: unknown) {
  return Date.parse(text(value)) || 0;
}

export function coordinationTimeline({ goal, inputs, turns, notices, progress, focus }: {
  goal: string;
  inputs: RecordValue[];
  turns: RecordValue[];
  notices: RecordValue[];
  progress?: RecordValue[];
  focus?: NoticeFocus;
}) {
  const timeline: TimelineEntry[] = [];
  for (const row of inputs) {
    const instant = time(row.created_at);
    const embeddedReceipts: RecordValue[] = [];
    timeline.push({ kind: "input", row, instant, embeddedReceipts });
    for (const receipt of records(row.completions)) {
      if (focus?.kind === "delivery" && receipt.id !== focus.id) continue;
      const published = time(receipt.published_at);
      if (focus || !instant || published < instant) embeddedReceipts.push(receipt);
      else timeline.push({ kind: "delivery", row: receipt, instant: published });
    }
  }
  for (const row of turns) timeline.push({ kind: "turn", row, instant: time(row.created_at) });
  for (const row of notices) {
    if (hasCoordinationUpdate(row, goal)) timeline.push({ kind: "notice", row, instant: time(row.published_at) });
  }
  for (const row of progress ?? []) timeline.push({ kind: "progress", row, instant: time(row.created_at) });
  return timeline.sort((a, b) => a.instant - b.instant);
}

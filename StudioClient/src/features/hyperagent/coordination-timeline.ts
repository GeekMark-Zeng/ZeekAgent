import { records, text, type RecordValue } from "../../state/records";
import { hasCoordinationUpdate } from "./CoordinationUpdates";
import type { NoticeFocus } from "./NotificationInbox";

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

function time(value: unknown) {
  return Date.parse(text(value)) || 0;
}

export function coordinationTimeline({ goal, inputs, turns, notices, progress, focus }: {
  goal: string;
  inputs: RecordValue[];
  turns: RecordValue[];
  notices: RecordValue[];
  progress?: RecordValue;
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
  if (progress) timeline.push({ kind: "progress", row: progress, instant: time(progress.created_at) });
  return timeline.sort((a, b) => a.instant - b.instant);
}

import { record, text, type RecordValue } from "../../state/records";

export function planMessageAnchor(messages: RecordValue[], phase: RecordValue) {
  const boundary = Date.parse(text(record(phase.details).completed_at));
  if (!Number.isFinite(boundary)) return undefined;
  return messages
    .filter((message) => Date.parse(text(message.created_at)) <= boundary)
    .at(-1);
}

import type { ServiceEvent } from "../../client-sdk/protocol";
import type { EventPosition } from "../../client-sdk/generated/models/EventPosition";
import { record } from "../records";

export function noticePosition(event: ServiceEvent): EventPosition | undefined {
  const { database_epoch } = event.payload;
  if (!event.type.startsWith("hyper.notification.") || typeof database_epoch !== "string" ||
    !database_epoch || !Number.isSafeInteger(event.sequence) || event.sequence < 1) return undefined;
  return { database_epoch, sequence: event.sequence };
}

// Undefined means an unconditional refresh. A legacy event or a different generation
// cannot be discarded by comparing its sequence to the current snapshot.
export function mergePositions(first?: EventPosition, second?: EventPosition): EventPosition | undefined {
  if (!first || !second || first.database_epoch !== second.database_epoch) return undefined;
  return first.sequence >= second.sequence ? first : second;
}

export function coversPosition(data: unknown, target: EventPosition): boolean {
  const { database_epoch, sequence } = record(record(data).event_position);
  return database_epoch === target.database_epoch && typeof sequence === "number" &&
    Number.isSafeInteger(sequence) && sequence >= target.sequence;
}

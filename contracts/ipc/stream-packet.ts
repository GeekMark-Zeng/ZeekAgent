import type { BridgeEvent } from "../../packages/client-sdk/protocol";

export type StreamMessage = Extract<BridgeEvent, { type: "stream_event" }>;
export const maxStreamBatch = 16;

// Only the trusted host and preload exchange batches. The public listener remains per event.
export type StreamPacket = BridgeEvent | {
  type: "stream_batch";
  subscription_id: string;
  events: readonly StreamMessage[];
};

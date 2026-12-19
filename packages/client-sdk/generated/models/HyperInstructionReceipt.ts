// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperInstructionReceipt = { "id": string; "source_input_id": string; "input_revision": number; "message_id": string; "message_version": number; "message_digest": string; "turn_id": string; "text": string; "status"?: "delivered"; "delivered_at": string; "source_excerpt"?: (string | null); "reply"?: (Schemas["HyperInstructionReply"] | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperConversationTurn = { "reply_to"?: (Schemas["HyperMessageQuote"] | null); "id": string; "conversation_id": string; "text": string; "status": "pending" | "reply" | "clarify" | "delegated" | "failed"; "created_at": string; "responded_at"?: (string | null); "reply"?: (string | null); "model_ref"?: (string | null); "reason"?: (string | null); "objective_id"?: (string | null); "input_id"?: (string | null); "activity"?: ("queued" | "running" | "cancelling" | null) };

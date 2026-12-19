// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperConversationJobResult = { "kind"?: "hyper_conversation"; "turn_id": string; "model_ref"?: (string | null); "reason"?: (string | null); "fallback"?: (Schemas["HyperModelFallback"] | null); "usage"?: Schemas["Usage"] };

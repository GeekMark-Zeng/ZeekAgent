// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type OutputRate = { "run_id": string; "invocation_id"?: (string | null); "mode": "realtime" | "average"; "tokens_per_second"?: (number | null); "estimated": boolean; "incomplete"?: boolean; "output_tokens"?: (number | null); "model_duration_ms"?: number; "model_calls"?: number; "window_ms"?: number; "refresh_ms"?: number; "sampled_at": string; "model_activity"?: (Schemas["ModelActivity"] | null) };

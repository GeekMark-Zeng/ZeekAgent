// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type PipelineSettings = { "enabled"?: boolean; "intent"?: "auto" | "always" | "off"; "intent_model_ref"?: (string | null); "intent_max_output_tokens"?: (number | null); "verification"?: Schemas["VerificationSettings"] };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SessionFromMessage = { "harness_mode"?: ("standard" | "sim" | null); "verification_strategy"?: ("standard" | "goal" | null); "reasoning_effort"?: string | null; "permission_level"?: "workspace_readonly" | "workspace_full" | "full"; "workspace_id": (string | null); "execution_mode": "trusted_local" | "isolated"; "input": Schemas["UserInput"]; "model_ref"?: (string | null) };

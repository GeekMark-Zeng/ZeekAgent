// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SessionFromMessage = { "reasoning_effort"?: string | null; "permission_level"?: "workspace_readonly" | "workspace_full" | "full"; "workspace_id": (string | null); "execution_mode": "trusted_local" | "isolated"; "input": Schemas["UserInput"]; "mode"?: (string | null); "model_ref"?: (string | null) };

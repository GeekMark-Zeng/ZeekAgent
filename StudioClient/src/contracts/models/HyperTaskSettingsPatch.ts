// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperTaskSettingsPatch = (({ "database_epoch": string; "control_epoch": number; "objective_control_epoch": number; "expected_run_id"?: (string | null); "model_ref"?: (string | null); "reasoning_effort"?: (string | null); "permission_level"?: "workspace_readonly" | "workspace_full" | "full"; "apply_mode"?: "next_turn" | "stop_then_restart" }) & (unknown | unknown | unknown));

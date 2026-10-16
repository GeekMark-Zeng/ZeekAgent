// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Development = { "id": string; "session_id": string; "goal": string; "acceptance_criteria"?: Array<string>; "status"?: "open" | "active" | "waiting" | "paused" | "completed" | "cancelled" | "recovery_required"; "mode": string; "revision"?: number; "execution_epoch"?: number; "active_run_id"?: (string | null); "created_at": string; "updated_at": string; "completed_at"?: (string | null); "baseline_refresh_required"?: boolean; "module_pipeline"?: (Schemas["ModulePipelineState"] | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperAgentSummary = { "session_id": string; "workspace_id": string; "workspace_name": string; "session_title": string; "updated_at": string; "run_id": (string | null); "run_status": ("queued" | "running" | "waiting_approval" | "waiting_input" | "paused" | "cancelling" | "cancelled" | "failed" | "succeeded" | "recovery_required" | null) };

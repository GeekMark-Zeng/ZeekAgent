// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperExecutionResult = { "task_id": string; "workspace_id": string; "workspace_name": string; "session_id": string | null; "status": "completed" | "failed" | "incomplete"; "verification_status"?: "completed" | "incomplete" | "not_applicable" | null; "verification_issue"?: "failed" | "blocked" | "stale" | null };

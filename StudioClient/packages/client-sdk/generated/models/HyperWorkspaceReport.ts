// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperWorkspaceReport = { "workspace_purpose"?: (string | null); "id": string; "kind": "progress" | "result" | "needs_decision" | "delivery"; "version": number; "digest": string; "workspace_id": string; "workspace_name": string; "task_id": string; "session_id": string; "run_id": string; "generation": number; "summary": string; "created_at": string; "review_id"?: (string | null) };

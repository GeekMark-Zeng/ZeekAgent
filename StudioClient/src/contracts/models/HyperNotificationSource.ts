// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperNotificationSource = { "kind": "approval" | "question" | "message" | "run" | "target" | "working_copy" | "workspace_report"; "id": string; "version": number; "task_id"?: (string | null); "workspace_id"?: (string | null); "workspace_name"?: (string | null); "session_id"?: (string | null); "run_id"?: (string | null); "generation"?: (number | null); "label"?: (string | null); "digest"?: (string | null); "report_kind"?: ("result" | "needs_decision" | null) };

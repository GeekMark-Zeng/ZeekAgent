// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperSettledWorkspace = { "task_id": string; "workspace_name": string; "status": "completed" | "incomplete" | "not_applicable" | "failed" | "cancelled" | "unavailable"; "blocker"?: (string | null); "result"?: (Schemas["HyperProgressReportPreview"] | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperWorkspaceRegistrationState = { "root_path": string; "status": "queued" | "running" | "cancelling" | "cancelled" | "failed" | "recovery_required" | "succeeded"; "job_id"?: (Schemas["Id"] | null); "outcome"?: ("registered" | "created" | "reused" | null); "workspace_id"?: (Schemas["Id"] | null); "reason"?: (string | null); "message"?: (string | null) };

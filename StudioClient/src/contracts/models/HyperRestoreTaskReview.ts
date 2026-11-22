// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperRestoreTaskReview = { "task_id": string; "backup": (Schemas["HyperRestoreTaskFacts"] | null); "last_known": (Schemas["HyperRestoreTaskFacts"] | null); "reason": "new_instruction_allowed" | "stopped" | "history_unavailable" | "execution_recorded" | "unknown_effects" | "workspace_changed" | "scope_changed" | "requires_reconciliation" | "readmitted"; "file_count"?: number };

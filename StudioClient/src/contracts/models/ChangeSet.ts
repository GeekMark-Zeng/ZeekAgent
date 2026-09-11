// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ChangeSet = { "id": string; "version"?: number; "created_at": string; "updated_at": string; "working_copy_id": string; "base_snapshot_id": string; "proposal_snapshot_id": string; "digest": string; "status": "ready" | "reviewed" | "applying" | "applied" | "partially_applied" | "conflict" | "rejected" | "recovery_required"; "file_count": number; "active_job_id"?: (string | null) };

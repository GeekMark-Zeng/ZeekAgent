// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RunChanges = { "run_id": string; "session_id": string; "status": "queued" | "running" | "waiting_approval" | "waiting_input" | "paused" | "cancelling" | "cancelled" | "failed" | "succeeded" | "recovery_required"; "revision": string; "files": Array<Schemas["RecordedFileChange"]>; "total": number; "next_offset"?: (number | null); "unknown_operations"?: number; "active_operations"?: number };

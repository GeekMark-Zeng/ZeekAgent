// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperObjectiveSummary = { "id": string; "title": string; "intent": "active" | "paused" | "stopped"; "closure": string; "review_required": boolean; "input_revision": number; "requirements_revision": number; "context_epoch": number; "control_epoch": number; "version": number; "created_at": string; "updated_at": string; "directory_status"?: ("queued" | "running" | "cancelling" | "cancelled" | "failed" | "recovery_required" | "created" | "registered" | "reused" | null) };

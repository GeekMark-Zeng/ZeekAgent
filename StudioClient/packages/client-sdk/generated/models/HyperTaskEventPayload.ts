// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperTaskEventPayload = { "workspace_id"?: string; "objective_id": string; "task_id": string; "source_version": number; "generation": number; "run_status": "queued" | "running" | "waiting_approval" | "waiting_input" | "paused" | "cancelling" | "cancelled" | "failed" | "succeeded" | "recovery_required" };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperTaskSummary = { "id": string; "objective_id": string; "workspace_id": string; "workspace_name": string; "outcome": string; "input_revision": number; "state": "registered" | "ready" | "dispatched" | "dispatch_blocked" | "waiting_dependency" | "awaiting_plan" | "paused" | "stopped" | "review_required" | "workspace_unavailable"; "ready_since": (string | null); "dependency_count": number; "version": number };

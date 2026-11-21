// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperState = { "coordinator_id"?: "hyperagent"; "database_epoch": string; "dispatch_enabled": boolean; "max_active_work_items"?: number; "config_revision": number; "coordinator_model_ref": (string | null); "effective_model_ref": (string | null); "model_source": "explicit" | "user_default"; "model_status": "ready" | "unconfigured" | "unavailable"; "model_reason"?: (string | null); "effective_from"?: "next_accepted_coordination_job" };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperTaskSettingsReceipt = { "task_id": string; "objective_id": string; "settings_revision": number; "requested_settings": Schemas["HyperExecutionPreferences"]; "model_effect": "next_turn" | "pending_restart" | "unchanged"; "permission_effect": "next_tool" | "next_run" | "unchanged"; "run_id"?: (string | null); "task_title"?: (string | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperObjectiveDetail = { "id": string; "title": string; "intent": "active" | "paused" | "stopped"; "closure": string; "review_required": boolean; "input_revision": number; "requirements_revision": number; "context_epoch": number; "control_epoch": number; "version": number; "created_at": string; "updated_at": string; "completion"?: (Schemas["HyperFinalNotice"] | null); "unassigned_required": number; "work_item_count": number; "planning"?: (Schemas["HyperPlanningReceipt"] | null) };

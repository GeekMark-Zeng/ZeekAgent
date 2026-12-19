// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperProgressSnapshot = { "captured_at": string; "plan_revision": number; "intent": "active" | "paused" | "stopped"; "closure": "open" | "completed"; "review_required": boolean; "unassigned_required": number; "activities": { [key: string]: number }; "highlights"?: Array<Schemas["HyperProgressHighlight"]>; "delivery_id"?: (string | null); "delivery_revision"?: (number | null); "verified_count"?: (number | null) };

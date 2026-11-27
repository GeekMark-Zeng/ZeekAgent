// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperPlanningReceipt = { "fallback"?: (Schemas["HyperModelFallback"] | null); "responded_at"?: (string | null); "input_revision": number; "status": "queued" | "planning" | "proposed" | "blocked" | "held" | "cancelled" | "superseded"; "job_id": (string | null); "model_ref": (string | null); "provider_name"?: (string | null); "reason"?: (string | null); "plan"?: (Schemas["HyperPlan"] | null); "summary"?: (string | null) };

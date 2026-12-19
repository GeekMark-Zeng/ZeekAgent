// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperPrerequisite = { "id": string; "upstream_outcome": string; "upstream_task_id": (string | null); "required_result": string; "state": "awaiting_workspace" | "awaiting_delivery" | "available" | "read" | "review_required"; "handoff"?: (Schemas["HyperHandoffReference"] | null) };

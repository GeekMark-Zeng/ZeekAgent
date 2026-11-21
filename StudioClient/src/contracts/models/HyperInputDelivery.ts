// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperInputDelivery = { "work_item_id": string; "workspace_id": string; "workspace_name": string; "outcome": string; "session_id": (string | null); "state": "pending" | "held" | "delivered" | "cancelled" | "superseded"; "reason"?: (string | null); "continue_from"?: (Schemas["HyperReportReference"] | null) };

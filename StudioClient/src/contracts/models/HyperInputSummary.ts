// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperInputSummary = { "file_handoffs"?: Array<Schemas["HyperFileHandoffState"]>; "id": string; "issuer_kind": "user" | "coordinator"; "text": string; "input_revision": number; "delivery_state": string; "execution_settings": (Schemas["HyperExecutionPreferences"] | null); "created_at": string; "planning"?: (Schemas["HyperPlanningReceipt"] | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperInputSummary = { "id": string; "issuer_kind": "user" | "coordinator"; "text": string; "input_revision": number; "delivery_state": string; "completions"?: Array<Schemas["HyperFinalNotice"]>; "execution_settings": (Schemas["HyperExecutionPreferences"] | null); "file_handoffs"?: Array<Schemas["HyperFileHandoffState"]>; "created_at": string; "planning"?: (Schemas["HyperPlanningReceipt"] | null); "deliveries"?: Array<Schemas["HyperInputDelivery"]> };

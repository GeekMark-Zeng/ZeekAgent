// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type CoordinationMemoryBasis = { "objective_id": string; "input_id": string; "input_revision": number; "input_digest": string; "start_offset": number; "end_offset": number; "strength": "user_statement" | "user_correction" | "inferred_experience" | "confirmed_experience"; "policy_revision"?: (number | null); "report"?: (Schemas["HyperReportReference"] | null) };

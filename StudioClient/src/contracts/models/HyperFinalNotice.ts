// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperFinalNotice = { "synthesis"?: (Schemas["HyperSynthesis"] | null); "reporting"?: (Schemas["HyperDeliveryReporting"] | null); "id": string; "input_revision": number; "requirements_revision": number; "outcome_count": number; "unverified_optional_count"?: number; "published_at": string; "joint_reports"?: Array<Schemas["HyperFinalReport"]> };

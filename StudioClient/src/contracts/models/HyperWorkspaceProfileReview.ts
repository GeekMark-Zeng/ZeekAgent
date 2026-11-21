// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperWorkspaceProfileReview = { "workspace_id": string; "version": number; "database_epoch": string; "description": string; "state": "unverified" | "verified" | "stale" | "review_needed" | "conflicting"; "verified_source"?: (Schemas["HyperPurposeEvidence"] | null); "checked_at"?: (string | null); "suggestions": Array<Schemas["HyperPurposeSuggestion"]>; "next_cursor"?: (string | null); "checked_state"?: ("unverified" | "verified" | "stale" | "review_needed" | "conflicting" | null) };

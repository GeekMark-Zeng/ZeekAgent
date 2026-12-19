// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type CoordinationMemory = { "id": string; "version"?: number; "created_at": string; "updated_at": string; "scope"?: "user"; "scope_id": string; "content": string; "category": "preference" | "structure" | "decision" | "constraint"; "confidence": number; "source_ids": Array<string>; "source_digest"?: (string | null); "never_forget": boolean; "status": "active" | "superseded" | "expired"; "supersedes"?: (string | null); "basis": Schemas["CoordinationMemoryBasis"]; "source_available"?: boolean };

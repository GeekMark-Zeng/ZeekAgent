// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Memory = { "id": string; "version": number; "created_at": string; "updated_at": string; "scope": "user" | "workspace"; "scope_id": Schemas["Id"]; "content": string; "category": "preference" | "structure" | "decision" | "constraint"; "confidence": number; "source_ids": Array<Schemas["Id"]>; "source_digest"?: (Schemas["Digest"] | null); "never_forget": boolean; "status": "active" | "superseded" | "expired"; "supersedes"?: (Schemas["Id"] | null); [key: string]: unknown };

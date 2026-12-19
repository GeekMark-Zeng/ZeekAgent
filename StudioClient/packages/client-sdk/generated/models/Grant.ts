// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Grant = { "id": string; "version": number; "created_at": string; "updated_at": string; "scope": Schemas["Scope"]; "scope_id": Schemas["Id"]; "fingerprint": Schemas["Digest"]; "target": Schemas["JsonObject"]; "execution_context": Schemas["ExecutionContext"]; "source_grant_id"?: (Schemas["Id"] | null); "revoked_at": (string | null); "expires_at": (string | null); [key: string]: unknown };

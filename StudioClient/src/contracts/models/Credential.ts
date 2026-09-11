// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Credential = { "id": string; "version": number; "created_at": string; "updated_at": string; "source": "system_keyring" | "env"; "kind": Schemas["CredentialKind"]; "label"?: string; "env_var"?: (string | null); "status": "available" | "system_keyring_unavailable" | "env_missing" | "unavailable" | "revoked"; "diagnostics": Array<Schemas["Diagnostic"]> };

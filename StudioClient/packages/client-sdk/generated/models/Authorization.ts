// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Authorization = { "id": string; "version": number; "created_at": string; "updated_at": string; "server_id": Schemas["Id"]; "status": "pending" | "authorized" | "denied" | "failed" | "expired"; "authorization_url": (string | null); "expires_at": string; "credential_ref": (Schemas["Id"] | null); "callback_url": string; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

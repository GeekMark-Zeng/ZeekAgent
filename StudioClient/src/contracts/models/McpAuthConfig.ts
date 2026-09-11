// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type McpAuthConfig = ({ "type": "none" } | { "type": "bearer"; "credential_ref": Schemas["Id"] } | { "type": "oauth2"; "credential_ref"?: (Schemas["Id"] | null); "scopes"?: Array<string>; "client_id"?: string; "authorization_url"?: string; "token_url"?: string; "pkce"?: true });

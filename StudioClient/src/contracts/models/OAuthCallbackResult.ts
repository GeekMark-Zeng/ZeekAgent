// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type OAuthCallbackResult = { "authorization_id": Schemas["Id"]; "status": "authorized" | "denied" | "failed"; "message": string; [key: string]: unknown };

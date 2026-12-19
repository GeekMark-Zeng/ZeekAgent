// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type McpServer = { "id": string; "version": number; "created_at": string; "updated_at": string; "name": string; "description"?: string; "connection": Schemas["McpConnectionConfig"]; "source": Schemas["ResourceSource"]; "enabled": boolean; "authorization_status": "not_required" | "required" | "pending" | "authorized" | "failed"; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type McpStatusEventPayload = { "server_id": Schemas["Id"]; "authorization_id"?: Schemas["Id"]; "tool_id"?: Schemas["Id"]; "connection_id"?: (Schemas["Id"] | null); "version": number; "status": string; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

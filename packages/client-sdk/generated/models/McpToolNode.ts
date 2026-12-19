// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type McpToolNode = { "type": "mcp_tool"; "input_schema": Schemas["JsonSchemaDocument"]; "output_schema": Schemas["JsonSchemaDocument"]; "bindings": { [key: string]: Schemas["Binding"] }; "permission"?: Schemas["Permission"]; "timeout_seconds"?: number; "on_error"?: Schemas["ErrorPolicy"]; "state_writes"?: Schemas["JsonObject"]; "server_ref": string; "tool_name": string; "join"?: "all" | "any" };

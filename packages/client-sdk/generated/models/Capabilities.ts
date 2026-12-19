// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Capabilities = { "api_version": "v1"; "openapi_version"?: "3.1.0"; "workflow_node_types": Array<"agent" | "branch" | "approval" | "mcp_tool" | "subgraph">; "execution_backends": Array<Schemas["ExecutionMode"]>; "pty": false; "client_authentication": "none"; "limits": Schemas["Limits"]; "diagnostics"?: Array<Schemas["Diagnostic"]>; "implemented_operations"?: Array<string>; [key: string]: unknown };

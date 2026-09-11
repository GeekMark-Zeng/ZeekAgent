// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ApprovalNode = { "type": "approval"; "input_schema": Schemas["JsonSchemaDocument"]; "output_schema": Schemas["JsonSchemaDocument"]; "bindings": { [key: string]: Schemas["Binding"] }; "permission"?: Schemas["Permission"]; "timeout_seconds"?: number; "on_error"?: Schemas["ErrorPolicy"]; "state_writes"?: Schemas["JsonObject"]; "prompt": string; "decision_field": string; "on_reject"?: "terminate" | "pause"; "join"?: "all" | "any" };

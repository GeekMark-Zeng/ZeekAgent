// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type BranchNode = { "type": "branch"; "input_schema": Schemas["JsonSchemaDocument"]; "output_schema"?: Schemas["JsonSchemaDocument"]; "bindings": { [key: string]: Schemas["Binding"] }; "permission"?: Schemas["Permission"]; "timeout_seconds"?: number; "on_error"?: Schemas["ErrorPolicy"]; "state_writes"?: Schemas["JsonObject"]; "rules": Array<{ "when": Schemas["JsonObject"]; "to": string }>; "default_to": string; "join"?: "all" | "any" };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type AgentNode = { "type": "agent"; "input_schema": Schemas["JsonSchemaDocument"]; "output_schema": Schemas["JsonSchemaDocument"]; "bindings": { [key: string]: Schemas["Binding"] }; "permission"?: Schemas["Permission"]; "timeout_seconds"?: number; "on_error"?: Schemas["ErrorPolicy"]; "state_writes"?: Schemas["JsonObject"]; "agent_ref": string; "model_ref": (string | null); "tools": Array<string>; "prompt"?: string; "join"?: "all" | "any"; "write_scope"?: Schemas["AgentWriteScope"] };

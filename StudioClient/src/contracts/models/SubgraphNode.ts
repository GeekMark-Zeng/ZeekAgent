// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SubgraphNode = { "type": "subgraph"; "input_schema": Schemas["JsonSchemaDocument"]; "output_schema": Schemas["JsonSchemaDocument"]; "bindings": { [key: string]: Schemas["Binding"] }; "permission"?: Schemas["Permission"]; "timeout_seconds"?: number; "on_error"?: Schemas["ErrorPolicy"]; "state_writes"?: Schemas["JsonObject"]; "workflow_ref": string; "workflow_digest": Schemas["Digest"]; "join"?: "all" | "any" };

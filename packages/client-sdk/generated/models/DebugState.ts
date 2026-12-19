// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type DebugState = { "checkpoint_ref": Schemas["CheckpointRef"]; "superstep": number; "next_nodes": Array<string>; "values": Schemas["JsonObject"]; "editable_fields": Array<string>; "debug_capabilities": Array<"state" | "step" | "node_breakpoints" | "update">; [key: string]: unknown };

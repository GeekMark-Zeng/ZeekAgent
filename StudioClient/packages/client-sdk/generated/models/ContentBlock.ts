// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ContentBlock = { "type": "text" | "image" | "reasoning" | "tool_call" | "tool_result" | "artifact"; "block_id"?: Schemas["Id"]; "text"?: (string | null); "artifact_id"?: (Schemas["Id"] | null); "tool_call_id"?: (Schemas["Id"] | null); "tool_name"?: (string | null); "data"?: Schemas["JsonValue"]; [key: string]: unknown };

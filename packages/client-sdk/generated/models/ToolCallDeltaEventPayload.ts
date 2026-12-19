// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ToolCallDeltaEventPayload = { "message_id"?: Schemas["Id"]; "block_id"?: Schemas["Id"]; "tool_call_id": Schemas["Id"]; "operation_id"?: (Schemas["Id"] | null); "tool_name": string; "delta_index": number; "arguments_delta": string; "arguments_reset"?: boolean; "source"?: "stream" | "final"; [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ToolExecutionEventPayload = { "tool_call_id": Schemas["Id"]; "operation_id": (Schemas["Id"] | null); "tool_name": string; "status": "not_started" | "running" | "succeeded" | "failed" | "unknown"; "input"?: Schemas["JsonObject"]; "output"?: Schemas["JsonValue"]; "output_artifact_id"?: (Schemas["Id"] | null); "error"?: (Schemas["Diagnostic"] | null); [key: string]: unknown };

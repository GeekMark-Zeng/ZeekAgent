// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type McpConnection = { "id": string; "version": number; "created_at": string; "updated_at": string; "server_id": Schemas["Id"]; "session_id": Schemas["Id"]; "execution_context": Schemas["ExecutionContext"]; "status": "disconnected" | "connecting" | "ready" | "idle" | "failed" | "closing"; "protocol_version"?: (string | null); "job_id"?: (Schemas["Id"] | null); "last_error"?: (Schemas["Diagnostic"] | null); [key: string]: unknown };

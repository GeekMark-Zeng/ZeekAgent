// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Turn = { "id": string; "version": number; "created_at": string; "updated_at": string; "session_id": Schemas["Id"]; "ordinal": number; "status": "queued" | "active" | "completed" | "failed" | "cancelled"; "input": Schemas["UserInput"]; "effective_run_id": (Schemas["Id"] | null); [key: string]: unknown };

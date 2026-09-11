// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type MemoryCreate = ({ "scope"?: "user" | "workspace"; "workspace_id"?: (Schemas["Id"] | null); "session_id"?: (Schemas["Id"] | null); "content": string; "category": "preference" | "structure" | "decision" | "constraint"; "never_forget"?: boolean });

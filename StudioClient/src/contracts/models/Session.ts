// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Session = { "id": string; "version": number; "created_at": string; "updated_at": string; "workspace_id": (Schemas["Id"] | null); "title": string; "mode": string; "model_ref"?: (string | null); "execution_mode": Schemas["ExecutionMode"]; "parent_session_id": (Schemas["Id"] | null); "working_copy_id": (Schemas["Id"] | null); "active_run_id": (Schemas["Id"] | null); "archived": boolean; "context_epoch": number; [key: string]: unknown };

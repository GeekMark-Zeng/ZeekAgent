// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkspaceAvailability = { "workspace_id": string; "workspace_version": number; "root_path": string; "status": "available" | "missing" | "inaccessible" | "changed" | "unknown"; "checked_at": string };

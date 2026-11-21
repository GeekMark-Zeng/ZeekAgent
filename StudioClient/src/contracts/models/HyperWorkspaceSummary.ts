// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperWorkspaceSummary = { "id": string; "version": number; "name": string; "root_path": string; "description"?: string; "aliases"?: Array<string>; "binding_revision"?: (number | null); "location_epoch"?: number; "recent_match"?: (Schemas["HyperWorkspaceActivityRef"] | null) };

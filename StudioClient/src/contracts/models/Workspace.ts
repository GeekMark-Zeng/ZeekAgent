// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Workspace = { "description"?: string; "aliases"?: Array<string>; "modified_at"?: (string | null); "id": string; "version"?: number; "created_at": string; "updated_at": string; "archived"?: boolean; "deleted_at"?: (string | null); "root_path": string; "name": string; "vcs_kind": "git" | "none"; "configuration_version"?: number; "execution_backends"?: Array<"trusted_local" | "isolated">; "diagnostics"?: Array<Schemas["Diagnostic"]> };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ResourceSource = { "scope": "builtin" | "legacy" | "user_common" | "user_zeek" | "workspace_common" | "workspace_zeek" | "plugin"; "scope_id"?: (Schemas["Id"] | null); "path"?: (string | null); "qualified_name": string; "writable": boolean; "digest"?: (Schemas["Digest"] | null); [key: string]: unknown };

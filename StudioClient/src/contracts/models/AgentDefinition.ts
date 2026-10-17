// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type AgentDefinition = ({ "name": string; "type": "main" | "sub"; "description"?: string; "extends"?: "builtin"; "system_prompt"?: string; "model_ref"?: (string | null); "tools"?: Array<string>; "skills"?: Array<string>; "delegation"?: Schemas["DelegationPolicy"]; "permission"?: "workspace_readonly" | "workspace_full" | "full"; "collaboration_mode"?: "none" | "ultrabuild" | "deepbuild" });

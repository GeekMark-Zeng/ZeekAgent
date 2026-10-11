// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type AgentDefinition = ({ "name": string; "type": "main" | "sub"; "description"?: string; "extends"?: "builtin"; "system_prompt"?: string; "model_ref"?: (string | null); "tools"?: Array<string>; "skills"?: Array<string>; "sub_agents"?: Array<string>; "permission"?: Schemas["Permission"]; "collaboration_mode"?: "legacy" | "ultrabuild" | "deepbuild" });

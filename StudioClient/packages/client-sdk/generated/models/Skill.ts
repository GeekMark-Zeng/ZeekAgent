// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Skill = { "id": string; "version": number; "created_at": string; "updated_at": string; "definition": Schemas["SkillDefinition"]; "source": Schemas["ResourceSource"]; "enabled": boolean; "resource_paths": Array<string>; "overridden_sources"?: Array<Schemas["ResourceSource"]>; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Agent = { "id": string; "version": number; "created_at": string; "updated_at": string; "definition": Schemas["AgentDefinition"]; "source": Schemas["ResourceSource"]; "enabled": boolean; "effective_tools": Array<string>; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

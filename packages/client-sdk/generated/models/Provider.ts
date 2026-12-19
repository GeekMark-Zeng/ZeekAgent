// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Provider = { "id": string; "version": number; "created_at": string; "updated_at": string; "definition": Schemas["ProviderDefinition"]; "source": Schemas["ResourceSource"]; "enabled": boolean; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

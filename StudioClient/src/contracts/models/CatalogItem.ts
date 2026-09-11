// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type CatalogItem = { "id": Schemas["Id"]; "name": string; "description": string; "qualified_name"?: string; "available": boolean; "source"?: Schemas["ResourceSource"]; "diagnostics"?: Array<Schemas["Diagnostic"]>; [key: string]: unknown };

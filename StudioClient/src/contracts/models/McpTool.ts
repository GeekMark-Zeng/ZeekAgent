// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type McpTool = { "id": string; "version": number; "created_at": string; "updated_at": string; "server_id": Schemas["Id"]; "name": string; "qualified_name": string; "description"?: string; "input_schema": Schemas["JsonSchemaDocument"]; "output_schema"?: (Schemas["JsonSchemaDocument"] | null); "enabled": boolean; "catalog_digest": Schemas["Digest"]; "catalog_approved": boolean; "annotations"?: Schemas["JsonObject"]; [key: string]: unknown };

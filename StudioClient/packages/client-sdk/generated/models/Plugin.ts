// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Plugin = { "id": string; "version": number; "created_at": string; "updated_at": string; "name": string; "package_version": string; "package_digest": Schemas["Digest"]; "source": Schemas["ResourceSource"]; "enabled": boolean; "environment_id"?: (Schemas["Id"] | null); "components": Array<Schemas["ResourceSource"]>; "status": "installed" | "disabled" | "unavailable"; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

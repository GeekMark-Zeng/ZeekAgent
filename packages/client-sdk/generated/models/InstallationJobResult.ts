// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type InstallationJobResult = { "kind": "installation"; "resource_kind": "skill" | "plugin"; "installed_resource_id": Schemas["Id"]; "environment_id": (Schemas["Id"] | null); [key: string]: unknown };

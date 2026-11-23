// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkspaceRegistrationJobResult = { "kind": "workspace_registration"; "outcome": "registered" | "created" | "reused"; "root_path": string; "workspace_id": Schemas["Id"]; "source_input_id": Schemas["Id"] };

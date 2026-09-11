// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkspaceImportJobResult = { "kind": "workspace_import"; "workspace_id": Schemas["Id"]; "imported_counts": { [key: string]: number }; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

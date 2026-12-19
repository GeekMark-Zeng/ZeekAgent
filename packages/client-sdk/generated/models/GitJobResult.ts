// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type GitJobResult = { "kind": "git"; "operation_id": Schemas["Id"]; "head": string; "branch": string; "diagnostics"?: Array<Schemas["Diagnostic"]>; [key: string]: unknown };

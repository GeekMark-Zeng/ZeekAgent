// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Workspace = { "id": string; "version": number; "created_at": string; "updated_at": string; "root_path": string; "name": string; "vcs_kind": "git" | "none"; "configuration_version": number; "execution_backends"?: Array<Schemas["ExecutionMode"]>; "diagnostics"?: Array<Schemas["Diagnostic"]>; [key: string]: unknown };

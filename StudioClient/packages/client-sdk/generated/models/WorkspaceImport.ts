// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkspaceImport = { "source_ref": Schemas["SourceReference"]; "selection": Array<"configuration" | "sessions" | "memories" | "workflows" | "skills" | "agents">; "conflict_policy"?: "reject" | "rename" };

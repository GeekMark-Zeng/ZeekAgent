// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type IndexRebuildJobResult = { "kind"?: "index_rebuild"; "index_name": "memory_keyword" | "memory_semantic"; "items_indexed": number; "items_skipped"?: number; "scope"?: "user" | "workspace"; "workspace_id"?: (string | null); "usage"?: Schemas["Usage"]; "diagnostics"?: Array<Schemas["Diagnostic"]> };

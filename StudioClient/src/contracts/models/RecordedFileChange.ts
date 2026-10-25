// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RecordedFileChange = { "path": string; "kind": "add" | "modify" | "delete"; "before_hash"?: (string | null); "after_hash"?: (string | null); "before_artifact_id"?: (string | null); "after_artifact_id"?: (string | null); "continuous"?: boolean; "added_lines"?: (number | null); "deleted_lines"?: (number | null); "line_stats_unavailable"?: (string | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type FileChangePreview = { "path": string; "page"?: (Schemas["ChangeTextPage"] | null); "diff"?: string; "added_lines"?: (number | null); "deleted_lines"?: (number | null); "binary"?: boolean; "truncated"?: boolean; "omitted_reason"?: ("binary" | "size_limit" | "line_limit" | "comparison_limit" | "metadata_only" | "snapshot_unavailable" | "intervening_changes" | "conflict" | null); "before_artifact_id"?: (string | null); "after_artifact_id"?: (string | null) };

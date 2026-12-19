// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type FileBoundary = { "snapshot_id": string; "message_id": (string | null); "message_version": (number | null); "message_ordinal": number; "at_requested_message": boolean; "digest": string; "captured_at": string; "kind": "worktree" | "snapshot"; "head": (string | null); "manifest_artifact_id": (string | null); "content_url": (string | null) };

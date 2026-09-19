// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SessionDeleteJobResult = { "kind"?: "session_delete"; "session_id": string; "deleted_messages"?: number; "retained_shared_messages"?: number; "deleted_artifacts"?: number; "deleted_snapshots"?: number; "deleted_blobs"?: number; "deleted_working_copies"?: number };

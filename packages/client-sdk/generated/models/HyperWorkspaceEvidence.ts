// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperWorkspaceEvidence = { "joint"?: (Schemas["HyperJointAttempt"] | null); "session_id": string; "task_id": string; "run_id": string; "generation": number; "snapshot_id": string; "snapshot_digest": string; "message_id": string; "message_version": number; "message_digest": string; "check": string; "summary_digest"?: (string | null); "process_ids": Array<string>; "workspace_id": string; "workspace_name": string };

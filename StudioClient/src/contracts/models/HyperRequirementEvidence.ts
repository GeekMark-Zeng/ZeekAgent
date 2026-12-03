// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperRequirementEvidence = { "session_id"?: (string | null); "summary_digest"?: (string | null); "joint"?: (Schemas["HyperJointAttempt"] | null); "task_id": string; "run_id": string; "generation": number; "snapshot_id": string; "snapshot_digest": string; "message_id": string; "message_version": number; "message_digest": string; "check": string; "process_ids": Array<string> };

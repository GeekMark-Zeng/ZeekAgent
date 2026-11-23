// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type OperationResolution = { "expected_version": number; "action_digest": Schemas["Digest"]; "outcome": "confirmed_succeeded" | "confirmed_not_executed" | "abort"; "evidence_artifact_ids": Array<Schemas["Id"]>; "result"?: Schemas["JsonValue"]; "note": string; "database_epoch"?: string | null };

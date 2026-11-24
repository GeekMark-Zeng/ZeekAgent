// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperRequirement = { "id": string; "source_input_id": string; "input_revision": number; "start": number; "end": number; "text": string; "owner_task_id": (string | null); "participants": Array<Schemas["HyperRequirementParticipant"]>; "state": "unassigned" | "awaiting_workspace" | "awaiting_evidence" | "joint_evidence_required" | "local_verified" | "joint_verified" | "evidence_stale" | "review_required"; "evidence"?: (Schemas["HyperRequirementEvidence"] | null); "required"?: boolean };

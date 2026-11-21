// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperAcceptanceAssignment = { "requirement_id": string; "text": string; "owner_task_id": string; "owner_outcome": string; "owner_workspace_name": string; "participant_task_ids": Array<string>; "source_report_id": string; "previous_owner"?: (Schemas["HyperRequirementParticipant"] | null) };

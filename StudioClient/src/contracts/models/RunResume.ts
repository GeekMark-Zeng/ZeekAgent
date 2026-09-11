// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RunResume = ({ "expected_version": number; "expected_generation": number; "action": "continue" | "replay"; "checkpoint_ref": Schemas["CheckpointRef"]; "resume_values"?: Schemas["JsonObject"]; "preview_id"?: Schemas["Id"]; "impact_digest"?: Schemas["Digest"] });

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type DebugUpdate = ({ "expected_version": number; "expected_generation": number; "checkpoint_ref": Schemas["CheckpointRef"]; "mode": "update" | "skip"; "values"?: Schemas["JsonObject"]; "node_id"?: string; "replacement_output"?: Schemas["JsonValue"] });

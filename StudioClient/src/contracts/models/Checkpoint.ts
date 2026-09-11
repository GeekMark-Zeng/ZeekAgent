// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Checkpoint = { "checkpoint_ref": Schemas["CheckpointRef"]; "recoverable": boolean; "reason"?: (string | null); "superstep": number; "protected_by": Array<Schemas["Id"]>; "source_run_id": Schemas["Id"]; "generation": number; [key: string]: unknown };

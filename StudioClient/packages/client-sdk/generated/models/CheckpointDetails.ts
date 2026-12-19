// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type CheckpointDetails = { "session_id": string; "source_run_id": string; "checkpoint_id": string; "section": "paths" | "passed" | "blocked" | "failed"; "total": number; "next_offset": (number | null); "paths": Array<string>; "items": Array<Schemas["CheckpointCriterion"]> };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ApplyJobResult = { "kind": "apply"; "changeset_id": string; "status": "applied" | "partially_applied" | "conflict"; "files": Array<Schemas["ApplyFileResult"]> };

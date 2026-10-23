// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type AcceptanceEvidence = { "requirement": string; "status": "passed" | "failed" | "blocked"; "evidence": string; "dependency_paths": Array<string>; "process_ids"?: Array<string> };

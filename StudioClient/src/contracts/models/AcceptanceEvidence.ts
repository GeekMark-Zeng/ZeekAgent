// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type AcceptanceEvidence = { "criterion_id"?: (string | null); "failure_origin"?: ("product" | "test_harness" | null); "obligation_id"?: (string | null); "requirement": string; "status": "passed" | "failed" | "blocked"; "evidence": string; "dependency_paths": Array<string>; "process_ids"?: Array<string> };

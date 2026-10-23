// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type VerificationReport = { "user_answer"?: (string | null); "status": "passed" | "failed" | "blocked" | "skipped"; "summary": string; "findings": Array<string>; "affected_paths": Array<string>; "dependency_paths": Array<string>; "process_ids": Array<string>; "acceptance_items"?: Array<Schemas["AcceptanceEvidence"]> };

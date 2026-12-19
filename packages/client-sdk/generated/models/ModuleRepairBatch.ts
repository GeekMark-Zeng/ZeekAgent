// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ModuleRepairBatch = { "id": string; "module_ids": Array<string>; "scope_ids": Array<string>; "feedback": string; "dispatched"?: Array<string>; "fingerprint": string; "issue_fingerprint"?: (string | null); "check_fingerprints"?: { [key: string]: unknown }; "remaining_criteria"?: (Array<string> | null); "strategy_adjustment"?: boolean };

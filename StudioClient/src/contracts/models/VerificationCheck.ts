// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type VerificationCheck = { "name": string; "agent": string; "stage": "test" | "review" | "lint"; "instructions": string; "paths"?: Array<string>; "requires_process"?: boolean; "required"?: boolean; "enabled"?: boolean };

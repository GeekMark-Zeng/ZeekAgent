// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type VerificationCheck = { "outcome_requirements"?: Array<Schemas["OutcomeRequirement"]>; "coverage_requirements"?: Array<Schemas["CoverageRequirement"]>; "name": string; "executor"?: "command" | "worker"; "template_ref"?: (string | null); "command"?: (Schemas["CommandInput"] | null); "stage": "test" | "review" | "lint"; "instructions": string; "paths"?: Array<string>; "requires_process"?: boolean; "required"?: boolean; "enabled"?: boolean };

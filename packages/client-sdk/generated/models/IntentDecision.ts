// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type IntentDecision = { "acceptance_outcomes"?: Array<Schemas["UserOutcome"]>; "intent": "code_change" | "question" | "debug" | "research"; "complexity": "simple" | "moderate" | "complex"; "estimated_files": number; "needs_verification": boolean; "independent_verification"?: boolean; "verification_risks"?: Array<"permissions" | "credentials" | "isolation" | "data_integrity" | "recovery" | "destructive_effects">; "reason": string };

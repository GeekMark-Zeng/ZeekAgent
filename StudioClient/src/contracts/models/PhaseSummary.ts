// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type PhaseSummary = { "intent"?: (Schemas["IntentDecision"] | null); "details"?: { [key: string]: unknown }; "phase": "context" | "intent" | "plan" | "execute" | "verify" | "fix" | "response"; "iteration": number; "status": "started" | "completed" | "skipped" | "failed"; "reason"?: (string | null); "usage": Schemas["Usage"]; "generation"?: number | null; [key: string]: unknown };

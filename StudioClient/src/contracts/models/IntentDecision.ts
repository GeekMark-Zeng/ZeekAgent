// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type IntentDecision = { "intent": "code_change" | "question" | "debug" | "research"; "complexity": "simple" | "moderate" | "complex"; "estimated_files": number; "needs_verification": boolean; "suggested_sub_agents": Array<string>; "reason": string };

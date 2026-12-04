// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperSynthesis = { "requirements": Array<string>; "status": "awaiting_evidence" | "reviewing" | "blocked" | "verified"; "reason"?: (string | null); "summary"?: (string | null); "next_steps"?: Array<string>; "citations"?: Array<Schemas["SynthesisCitation"]>; "assessment_digest"?: (string | null) };

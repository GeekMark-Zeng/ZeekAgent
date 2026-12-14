// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type TurnCreate = { "harness_mode"?: ("standard" | "sim" | null); "verification_policy_target"?: (Schemas["VerificationPolicyTarget"] | null); "verification_strategy"?: ("standard" | "goal" | null); "input": Schemas["UserInput"]; "model_ref"?: (string | null); "busy_action"?: "reject" | "queue"; "development_action"?: "auto" | "new" | "continue"; "development_id"?: (string | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type TurnCreate = { "input": Schemas["UserInput"]; "mode"?: string; "model_ref"?: (string | null); "busy_action"?: "reject" | "queue"; "development_action"?: "auto" | "new" | "continue"; "development_id"?: (string | null) };

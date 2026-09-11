// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RunInput = { "id": string; "version": number; "created_at": string; "updated_at": string; "run_id": Schemas["Id"]; "kind": "steer" | "answer"; "status": "pending" | "applied" | "rejected" | "superseded"; "expected_generation": number; "applied_generation": (number | null); "input": Schemas["UserInput"]; "question_id"?: (Schemas["Id"] | null); [key: string]: unknown };

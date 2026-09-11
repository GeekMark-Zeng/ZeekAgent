// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RunQuestion = { "id": string; "version": number; "created_at": string; "updated_at": string; "run_id": Schemas["Id"]; "generation": number; "status": "pending" | "answer_received" | "answered" | "superseded" | "cancelled"; "prompt": string; "input_schema": Schemas["JsonSchemaDocument"]; "reason": string; "input_id"?: (Schemas["Id"] | null); [key: string]: unknown };

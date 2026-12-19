// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type AttemptEventPayload = { "model_ref"?: (string | null); "attempt_id": Schemas["Id"]; "kind": "graph" | "model" | "tool"; "attempt_number": number; "status": "running" | "succeeded" | "failed" | "cancelled"; "supersedes_attempt_id"?: (Schemas["Id"] | null); [key: string]: unknown };

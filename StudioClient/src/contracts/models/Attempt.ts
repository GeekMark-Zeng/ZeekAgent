// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Attempt = { "output_performance"?: (Schemas["ModelOutputPerformance"] | null); "model_ref"?: (string | null); "id": string; "version": number; "created_at": string; "updated_at": string; "run_id": Schemas["Id"]; "invocation_id"?: (Schemas["Id"] | null); "parent_attempt_id"?: (Schemas["Id"] | null); "kind": "graph" | "model" | "tool"; "attempt_number": number; "status": "running" | "succeeded" | "failed" | "cancelled"; "error"?: (Schemas["Diagnostic"] | null); [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type JobAccepted = { "job_id": Schemas["Id"]; "status": "queued" | "running" | "waiting_approval"; "operation_id"?: (Schemas["Id"] | null); "links": { [key: string]: string }; [key: string]: unknown };

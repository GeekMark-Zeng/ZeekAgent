// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type JobEventPayload = { "job_id": Schemas["Id"]; "kind"?: string; "attempts"?: number; "updated_at"?: string; "working_copy_id"?: Schemas["Id"]; "version": number; "status": Schemas["JobStatus"]; "result_url"?: (string | null); [key: string]: unknown };

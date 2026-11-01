// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ModelActivity = { "state": "waiting" | "receiving" | "retrying"; "invocation_id": string; "attempt_id"?: (string | null); "retry_attempt"?: number; "max_retries"?: number; "reason"?: ("timeout" | "connection" | "service_unavailable" | "rate_limited" | "transient_error" | null) };

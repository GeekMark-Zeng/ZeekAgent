// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ErrorResponse = { "error": { "code": Schemas["ErrorCode"]; "message": string; "retryable": boolean; "request_id": Schemas["Id"]; "details"?: Schemas["JsonObject"]; [key: string]: unknown }; [key: string]: unknown };

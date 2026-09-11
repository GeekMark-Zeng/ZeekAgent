// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type MessageFailedEventPayload = { "message_id": Schemas["Id"]; "error": Schemas["Diagnostic"]; "effective_attempt_id"?: (Schemas["Id"] | null); [key: string]: unknown };

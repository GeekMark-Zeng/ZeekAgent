// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ContextEventPayload = { "context_id": Schemas["Id"]; "version": number; "source_message_ids"?: Array<Schemas["Id"]>; "tokens_before"?: (number | null); "tokens_after"?: (number | null); [key: string]: unknown };

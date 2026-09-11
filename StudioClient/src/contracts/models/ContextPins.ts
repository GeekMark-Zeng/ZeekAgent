// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ContextPins = { "version": number; "context_epoch": number; "message_ids": Array<string>; "requested_message_ids": Array<string>; "excluded_message_ids"?: Array<string>; "message_sources"?: Array<Schemas["ContextSource"]>; "estimated_tokens": number; [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type CompressionPreview = { "id": string; "version": number; "created_at": string; "updated_at": string; "preview_id": Schemas["Id"]; "context_version": number; "source_message_ids": Array<Schemas["Id"]>; "summary": string; "tokens_before": number; "tokens_after": number; "usage"?: Schemas["Usage"]; "expires_at": string; [key: string]: unknown };

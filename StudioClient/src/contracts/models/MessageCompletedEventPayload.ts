// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type MessageCompletedEventPayload = { "message_id": Schemas["Id"]; "block_id"?: Schemas["Id"]; "content_digest": Schemas["Digest"]; "message_url": string; [key: string]: unknown };

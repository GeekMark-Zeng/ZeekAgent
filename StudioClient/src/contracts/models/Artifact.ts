// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Artifact = { "id": string; "version": number; "created_at": string; "updated_at": string; "digest": Schemas["Digest"]; "media_type": string; "byte_length": number; "filename"?: (string | null); "status": "preparing" | "ready" | "unavailable"; "content_url": string; "origin": Schemas["JsonObject"]; [key: string]: unknown };

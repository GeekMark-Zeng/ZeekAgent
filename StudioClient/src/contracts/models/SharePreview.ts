// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SharePreview = { "id": string; "version": number; "created_at": string; "updated_at": string; "preview_id": Schemas["Id"]; "visibility": "public" | "secret"; "content_digest": Schemas["Digest"]; "files": Array<{ "name": string; "content": string; [key: string]: unknown }>; "excluded_artifact_ids": Array<Schemas["Id"]>; "expires_at": string; "description"?: string; [key: string]: unknown };

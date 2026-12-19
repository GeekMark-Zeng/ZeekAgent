// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkspacePreview = { "path": string; "kind": "directory" | "text" | "image" | "binary"; "entries"?: Array<Schemas["WorkspacePreviewEntry"]>; "next_offset"?: (number | null); "text"?: (string | null); "page"?: (Schemas["ChangeTextPage"] | null); "media_type"?: (string | null); "content_base64"?: (string | null); "byte_length"?: number; "truncated"?: boolean };

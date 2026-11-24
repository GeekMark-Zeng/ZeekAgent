// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperContextInputPassages = { "input_id": string; "input_revision": number; "mode": "full" | "excerpts"; "original_differs"?: boolean; "items": Array<Schemas["HyperContextPassage"]>; "next_cursor"?: string | null };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ChangeTextPage = { "document_id": string; "view": "diff" | "full" | "before" | "after"; "offset": number; "total_rows": number; "page_size": number; "rows": Array<Schemas["ChangeTextRow"]>; "comparison_status": "ready" | "pending" | "unavailable"; "change_spans"?: (Array<Array<number>> | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type MemorySearchResult = { "mode": "keyword" | "semantic"; "items": Array<{ "memory": Schemas["Memory"]; "score": (number | null); [key: string]: unknown }>; "diagnostics": Array<Schemas["Diagnostic"]>; "usage"?: Schemas["Usage"]; [key: string]: unknown };

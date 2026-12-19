// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperMemoryRetrieval = { "provider_id": string; "model": string; "status": "searched" | "unavailable" | "source_changed"; "indexed_items"?: number; "semantic_hits"?: number; "elapsed_ms"?: number; "usage"?: Schemas["Usage"] };

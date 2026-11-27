// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperReviewJobResult = { "fallback"?: (Schemas["HyperModelFallback"] | null); "memory_retrieval"?: (Schemas["HyperMemoryRetrieval"] | null); "kind"?: "hyper_review"; "objective_id": string; "review_id": string; "model_ref"?: (string | null); "reason"?: (string | null); "usage"?: Schemas["Usage"] };

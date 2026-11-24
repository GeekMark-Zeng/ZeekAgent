// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperReviewJobResult = { "kind"?: "hyper_review"; "objective_id": string; "review_id": string; "model_ref"?: (string | null); "reason"?: (string | null); "usage"?: Schemas["Usage"]; "memory_retrieval"?: (Schemas["HyperMemoryRetrieval"] | null); "fallback"?: (Schemas["HyperModelFallback"] | null) };

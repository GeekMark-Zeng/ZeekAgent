// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperCoordinationJobResult = { "kind"?: "hyper_coordination"; "objective_id": string; "input_revision": number; "model_ref"?: (string | null); "plan"?: (Schemas["HyperPlan"] | null); "reason"?: (string | null); "source_refs"?: Array<string>; "usage"?: Schemas["Usage"]; "memory_retrieval"?: (Schemas["HyperMemoryRetrieval"] | null); "history_window"?: (Schemas["HyperPlanningWindow"] | null); "fallback"?: (Schemas["HyperModelFallback"] | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperInquiryReceipt = { "id": string; "kind": "status" | "review"; "snapshot": Schemas["HyperProgressSnapshot"]; "status": "recorded" | "queued" | "running" | "answered" | "blocked" | "superseded"; "model_ref"?: (string | null); "reason"?: (string | null); "analysis"?: (Schemas["HyperReviewAdvice"] | null); "sources"?: Array<Schemas["HyperReportReference"]>; "assignments"?: Array<Schemas["HyperAcceptanceAssignment"]>; "dependency_changes"?: Array<Schemas["HyperDependencyChange"]> };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ModulePipelineState = { "plan": Schemas["ModulePipelinePlan"]; "revision"?: number; "baseline_snapshot": { [key: string]: unknown }; "owners"?: { [key: string]: unknown }; "deliveries"?: { [key: string]: unknown }; "publication_receipts"?: { [key: string]: Schemas["ModuleDelivery"] }; "checks"?: { [key: string]: unknown }; "repair_limit"?: (number | null); "repair_batches"?: Array<Schemas["ModuleRepairBatch"]>; "repair_requests"?: { [key: string]: string } };

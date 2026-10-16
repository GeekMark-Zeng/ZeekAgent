// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ModuleDelivery = { "module_id": string; "version": number; "snapshot": { [key: string]: unknown }; "dependency_versions"?: { [key: string]: unknown }; "status"?: "delivered" | "accepted" | "stale"; "summary": string; "publication_key": string; "owner_epoch"?: (number | null) };

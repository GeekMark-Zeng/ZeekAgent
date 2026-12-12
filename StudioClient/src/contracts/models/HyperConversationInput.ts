// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperConversationInput = { "planning"?: (Schemas["HyperPlanningReceipt"] | null); "workspace_registrations"?: Array<Schemas["HyperWorkspaceRegistrationState"]>; "id": string; "objective_id": string; "text": string; "created_at": string; "inquiry"?: (Schemas["HyperInquiryReceipt"] | null) };

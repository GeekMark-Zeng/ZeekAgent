// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ApprovalEventPayload = { "approval_id": Schemas["Id"]; "request_version": number; "operation_id": Schemas["Id"]; "action_digest": Schemas["Digest"]; "status": "pending" | "approved" | "rejected" | "superseded" | "expired"; [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperFileHandoffState = { "producer_workspace_id": string; "recipient_workspace_id": string; "path": string; "required_result"?: (string | null); "id": string; "version": number; "status": "active" | "revoked" | "review_required" | "superseded"; "producer_name": string; "recipient_name": string };

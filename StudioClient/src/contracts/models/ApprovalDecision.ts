// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ApprovalDecision = ({ "expected_version": number; "decision": "approve" | "reject" | "edit"; "action_digest": Schemas["Digest"]; "edited_args"?: (Schemas["JsonObject"] | null); "grant_scope"?: "none" | "session" | "workspace" | "user" });

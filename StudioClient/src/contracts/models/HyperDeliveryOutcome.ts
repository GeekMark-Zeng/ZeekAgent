// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperDeliveryOutcome = { "id": string; "requirement": string; "state": "local_verified" | "joint_verified" | "evidence_stale" | "review_required" | "optional_not_delivered"; "reply"?: (Schemas["HyperReportReference"] | null); "check"?: (string | null); "verification_summary"?: (string | null); "snapshot_digest"?: (string | null); "process_ids"?: Array<string>; "file_version"?: (Schemas["HyperSourceVersion"] | null); "required"?: boolean };

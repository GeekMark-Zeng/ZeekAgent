// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperNotification = { "id": string; "objective_id": string; "objective_title": string; "purpose": "approval" | "question" | "workspace_choice" | "blocked" | "stage" | "final" | "workspace_report"; "subject_id": string; "state": "pending" | "resolved" | "recorded" | "unavailable" | "review_required"; "semantic_revision": number; "read_revision": number; "published_at": string; "source_count": number; "source"?: (Schemas["HyperNotificationSource"] | null) };

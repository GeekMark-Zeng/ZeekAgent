// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SubagentTaskEventPayload = { "kind": "task"; "action": "cancel_requested"; "task_id": Schemas["Id"]; "development_id": Schemas["Id"]; "status": "queued" | "running" | "blocked" | "succeeded" | "accepted" | "failed" | "cancelling" | "cancelled" | "unknown"; "revision": number };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type AgentTaskMessage = { "id": string; "task_id": string; "sequence": number; "sender": "user" | "coordinator"; "kind": "clarification" | "context" | "guidance"; "content": string; "created_at": string; "delivered"?: boolean };

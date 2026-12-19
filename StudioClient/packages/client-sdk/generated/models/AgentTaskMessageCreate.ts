// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type AgentTaskMessageCreate = { "expected_revision": number; "expected_generation": number; "client_message_id": string; "kind"?: "clarification" | "context" | "guidance"; "content": string };

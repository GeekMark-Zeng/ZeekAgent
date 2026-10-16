// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type AgentTaskContract = { "agent"?: string; "task": string; "context"?: string; "acceptance_criteria": Array<string>; "non_goals"?: Array<string>; "writable_paths"?: Array<string>; "depends_on"?: Array<string>; "images"?: Array<Schemas["InputImageBlock"]>; "result_format"?: "summary" | "verification"; "owner_key"?: (string | null) };

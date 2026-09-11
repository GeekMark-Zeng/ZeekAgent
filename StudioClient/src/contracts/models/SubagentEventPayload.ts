// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SubagentEventPayload = { "invocation_id": Schemas["Id"]; "parent_invocation_id": Schemas["Id"]; "agent_name": string; "status": Schemas["RunStatus"]; "summary"?: (string | null); "context_url"?: string; [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SubagentInvocationEventPayload = { "kind": "invocation"; "invocation_id": Schemas["Id"]; "parent_invocation_id": (Schemas["Id"] | null); "agent_name": (string | null); "status": Schemas["RunStatus"]; "summary": (string | null); "context_url": string };

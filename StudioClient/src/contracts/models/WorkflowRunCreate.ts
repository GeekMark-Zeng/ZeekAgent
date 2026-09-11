// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkflowRunCreate = { "version_id": Schemas["Id"]; "session_id": Schemas["Id"]; "input": Schemas["JsonObject"]; "debug"?: boolean; "busy_action"?: "reject" | "queue" };

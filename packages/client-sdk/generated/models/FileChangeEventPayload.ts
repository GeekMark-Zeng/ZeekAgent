// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type FileChangeEventPayload = { "operation_id": Schemas["Id"]; "workspace_id": (Schemas["Id"] | null); "status": "succeeded" | "unknown" | "failed" };

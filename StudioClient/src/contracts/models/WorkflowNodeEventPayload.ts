// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkflowNodeEventPayload = { "workflow_version_id": Schemas["Id"]; "graph_path": Array<string>; "node_id": string; "native_task_id": string; "stage": "execute" | "complete"; "status": "started" | "completed" | "waiting" | "failed" | "cancelled" };

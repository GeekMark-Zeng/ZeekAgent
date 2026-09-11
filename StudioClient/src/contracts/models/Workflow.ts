// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Workflow = { "id": string; "version": number; "created_at": string; "updated_at": string; "name": string; "description": string; "source": Schemas["ResourceSource"]; "enabled": boolean; "current_version_id": (Schemas["Id"] | null); "node_types": Array<"agent" | "branch" | "approval" | "mcp_tool" | "subgraph">; "template_document"?: Schemas["WorkflowDocument"]; [key: string]: unknown };

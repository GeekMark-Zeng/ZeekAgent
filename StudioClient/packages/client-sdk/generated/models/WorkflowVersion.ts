// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkflowVersion = { "id": string; "version": number; "created_at": string; "updated_at": string; "workflow_id": Schemas["Id"]; "document": Schemas["WorkflowDocument"]; "document_digest": Schemas["Digest"]; "compiled_graph_digest": Schemas["Digest"]; "resource_digests": { [key: string]: Schemas["Digest"] }; "compiler_version": string; [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkflowConversion = ({ "source": "conversation" | "yaml" | "graph"; "target": "yaml" | "graph"; "session_id"?: Schemas["Id"]; "through_message_id"?: Schemas["Id"]; "yaml"?: string; "document"?: Schemas["WorkflowDocument"] });

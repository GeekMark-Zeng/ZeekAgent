// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RunExecutionLimit = { "development_history_only"?: boolean; "source_passages_verified"?: boolean; "allowed_model_routes"?: ({ [key: string]: string } | null); "id": Schemas["Id"]; "work_item_id": Schemas["Id"]; "mandate_id": Schemas["Id"]; "mandate_revision": number; "permission_level": "workspace_readonly" | "workspace_full" | "full"; "authorized_permission"?: ("workspace_readonly" | "workspace_full" | "full" | null); "permission_epoch"?: number };

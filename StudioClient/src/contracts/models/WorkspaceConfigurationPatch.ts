// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkspaceConfigurationPatch = { "permissions"?: Schemas["ToolPermissionSettings"]; "default_agent"?: string; "model_ref"?: (string | null); "execution_mode"?: Schemas["ExecutionMode"]; "memory"?: (Schemas["MemorySettings"] & unknown); "search"?: Schemas["SearchSettings"]; "context"?: Schemas["ContextSettings"] };

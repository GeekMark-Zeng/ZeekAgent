// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkspaceConfigurationPatch = { "harness_mode"?: "standard" | "sim"; "model_ref"?: (string | null); "execution_mode"?: "trusted_local" | "isolated"; "memory"?: Schemas["MemorySettings"]; "search"?: Schemas["SearchSettings"]; "context"?: Schemas["ContextSettings"]; "reset_fields"?: Array<string> };

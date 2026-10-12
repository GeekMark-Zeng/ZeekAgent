// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SettingsPatch = { "pipeline"?: Schemas["PipelineSettings"]; "limits"?: Schemas["Limits"]; "search"?: Schemas["SearchSettings"]; "memory"?: Schemas["MemorySettings"]; "default_model_ref"?: (string | null); "allowed_origins"?: Array<string>; "exports"?: Schemas["ExportSettings"]; "working_copies"?: Schemas["WorkingCopySettings"]; "forks"?: Schemas["ForkSettings"]; "context"?: Schemas["ContextSettings"]; "installations"?: Schemas["InstallationSettings"]; "default_agent"?: (string | null) };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ModelProfile = ({ "name": string; "context_window_tokens"?: number; "max_input_tokens"?: number; "max_output_tokens": number; "vision": boolean; "tool_calling": boolean; "structured_output": boolean; "reasoning"?: boolean; "reasoning_effort"?: (string | null); "reasoning_effort_levels"?: Array<string>; "image_media_types"?: Array<string>; "capability_source"?: "declared" | "discovered" | "tested" } & (unknown | unknown));

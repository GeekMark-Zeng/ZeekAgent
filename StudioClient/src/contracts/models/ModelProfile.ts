// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ModelProfile = { "name": string; "max_input_tokens": number; "max_output_tokens": number; "vision": boolean; "tool_calling": boolean; "structured_output": boolean; "reasoning"?: boolean; "image_media_types"?: Array<string>; "capability_source"?: "declared" | "discovered" | "tested" };

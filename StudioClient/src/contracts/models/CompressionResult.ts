// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type CompressionResult = ({ "action": "preview"; "preview": Schemas["CompressionPreview"]; [key: string]: unknown } | { "action": "apply"; "context": Schemas["Context"]; "effective_at"?: "next_turn" | "next_model_call"; [key: string]: unknown });

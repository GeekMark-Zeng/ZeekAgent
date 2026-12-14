// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type UsageBreakdown = { "requests": number; "input_tokens": (number | null); "output_tokens": (number | null); "total_tokens": (number | null); "cache_read_tokens": (number | null); "cache_creation_tokens": (number | null); "reasoning_tokens": (number | null); "partial_usage"?: { [key: string]: Schemas["UsageSubtotal"] } };

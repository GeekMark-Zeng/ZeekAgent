// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Usage = { "input_tokens"?: (number | null); "output_tokens"?: (number | null); "total_tokens"?: (number | null); "cost_amount"?: (number | null); "currency"?: (string | null); "estimated": boolean; "source": "provider" | "local_estimate" | "unavailable"; [key: string]: unknown };

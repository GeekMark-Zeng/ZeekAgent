// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RunMetrics = { "run_id": string; "harness_mode": ("standard" | "sim" | null); "harness_mode_source": ("draft" | "workspace" | "user" | "default" | null); "requests": number; "usage": Schemas["Usage"]; "actor": { [key: string]: Schemas["UsageBreakdown"] }; "activity": { [key: string]: Schemas["UsageBreakdown"] }; "input_estimates": { [key: string]: (number | null) }; "latest_input": { [key: string]: (number | null) }; "working_context": { [key: string]: (number | string) } };

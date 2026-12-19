// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Health = { "status": "ok" | "degraded" | "unavailable"; "service_version": string; "storage": "ready" | "unavailable"; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

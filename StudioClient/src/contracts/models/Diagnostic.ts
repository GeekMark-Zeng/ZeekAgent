// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Diagnostic = { "code": string; "message": string; "path"?: (string | null); "severity": "error" | "warning" | "info"; "details"?: Schemas["JsonObject"]; [key: string]: unknown };

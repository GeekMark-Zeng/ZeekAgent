// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ValidationResult = { "valid": boolean; "diagnostics": Array<Schemas["Diagnostic"]>; "compiled_graph_digest"?: (Schemas["Digest"] | null); "capabilities"?: Schemas["JsonObject"]; [key: string]: unknown };

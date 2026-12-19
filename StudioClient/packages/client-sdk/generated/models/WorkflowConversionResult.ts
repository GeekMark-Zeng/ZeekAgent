// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkflowConversionResult = { "document": (Schemas["WorkflowDocument"] | null); "yaml": (string | null); "diagnostics": Array<Schemas["Diagnostic"]>; "inferred_dependencies": Array<string>; "requires_confirmation": true; [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperInputSubmit = { "file_handoffs"?: Array<Schemas["HyperFileHandoff"]>; "database_epoch": string; "text": string; "execution_settings"?: (Schemas["HyperExecutionPreferences"] | null); "continue_from"?: (Schemas["HyperReportReference"] | null) };

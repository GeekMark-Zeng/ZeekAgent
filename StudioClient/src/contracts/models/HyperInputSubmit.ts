// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperInputSubmit = { "reply_to"?: (Schemas["HyperMessageQuote"] | null); "interpretation"?: ("conversation" | null); "continue_from"?: (Schemas["HyperReportReference"] | null); "file_handoffs"?: Array<Schemas["HyperFileHandoff"]>; "database_epoch": string; "text": string; "execution_settings"?: (Schemas["HyperExecutionPreferences"] | null); "new_task_settings"?: (Schemas["HyperExecutionPreferences"] | null) };

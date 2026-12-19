// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ProcessOutputEventPayload = { "process_id": Schemas["Id"]; "stream": "stdout" | "stderr"; "output_offset": number; "text": string; "artifact_id": Schemas["Id"]; [key: string]: unknown };

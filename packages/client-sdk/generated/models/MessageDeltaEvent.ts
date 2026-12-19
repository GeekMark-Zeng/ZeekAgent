// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type MessageDeltaEvent = { "schema_version": "1.0"; "event_id": Schemas["Id"]; "sequence": number; "session_id": Schemas["Id"]; "turn_id": (Schemas["Id"] | null); "run_id": Schemas["Id"]; "job_id": (Schemas["Id"] | null); "generation": number; "invocation_id": (Schemas["Id"] | null); "attempt_id": (Schemas["Id"] | null); "timestamp": string; "type": "message.delta" | "reasoning.delta"; "payload": Schemas["MessageDeltaEventPayload"]; [key: string]: unknown };

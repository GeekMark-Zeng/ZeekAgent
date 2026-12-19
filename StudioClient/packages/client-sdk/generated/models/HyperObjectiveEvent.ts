// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperObjectiveEvent = { "schema_version": "1.0"; "event_id": Schemas["Id"]; "sequence": number; "session_id": (Schemas["Id"] | null); "turn_id": (Schemas["Id"] | null); "run_id": (Schemas["Id"] | null); "job_id": (Schemas["Id"] | null); "generation": (number | null); "invocation_id": (Schemas["Id"] | null); "attempt_id": (Schemas["Id"] | null); "timestamp": string; "type": "hyper.objective.changed"; "payload": Schemas["HyperObjectiveEventPayload"]; [key: string]: unknown };

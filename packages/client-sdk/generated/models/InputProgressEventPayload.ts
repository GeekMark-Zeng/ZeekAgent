// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type InputProgressEventPayload = { "input_id": Schemas["Id"]; "status": "pending" | "applied" | "rejected" | "superseded"; "applied_generation": (number | null); [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RunRecoveryChangedEventPayload = { "operation_id": Schemas["Id"]; "operation_version": number; "operation_generation": number; "status": "unknown" | "succeeded" | "not_started" | "failed"; "source": "user" | "executor" };

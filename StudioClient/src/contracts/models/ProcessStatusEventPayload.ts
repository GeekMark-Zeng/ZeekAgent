// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ProcessStatusEventPayload = { "process_id": Schemas["Id"]; "version": number; "status": "starting" | "running" | "stopping" | "exited" | "failed" | "recovery_required"; "exit_code": (number | null); "termination_reason"?: (string | null); [key: string]: unknown };

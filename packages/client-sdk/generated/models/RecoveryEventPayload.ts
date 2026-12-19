// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RecoveryEventPayload = { "operation_ids": Array<Schemas["Id"]>; "reason": string; "available_actions": Array<"reconcile" | "resume" | "abort">; [key: string]: unknown };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type MemoryEventPayload = { "memory_id": Schemas["Id"]; "version": number; "action": "created" | "updated" | "deleted"; "namespace"?: "coordination"; [key: string]: unknown };

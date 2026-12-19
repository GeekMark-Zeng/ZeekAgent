// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperRestoreFile = { "id": string; "path": string; "backup": (Schemas["HyperRestoreFileVersion"] | null); "last_known": (Schemas["HyperRestoreFileVersion"] | null); "current_state"?: ("matches" | "changed" | "missing" | "unavailable" | null) };

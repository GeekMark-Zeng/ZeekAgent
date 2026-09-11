// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type MemorySearch = ({ "query": string; "scope": "user" | "workspace"; "workspace_id"?: (Schemas["Id"] | null); "mode"?: "auto" | "keyword" | "semantic"; "limit"?: number });

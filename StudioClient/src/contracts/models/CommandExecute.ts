// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type CommandExecute = ({ "name": "model" | "tree" | "fork" | "export" | "clear" | "help" | "agents" | "skills" | "mcp" | "permissions" | "goal"; "args": Schemas["JsonObject"]; "session_id"?: (Schemas["Id"] | null); "expected_version"?: number });

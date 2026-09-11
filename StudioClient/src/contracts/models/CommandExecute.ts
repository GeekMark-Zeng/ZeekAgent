// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type CommandExecute = ({ "name": "plan" | "build" | "model" | "tree" | "fork" | "export" | "clear" | "help" | "agents" | "skills" | "mcp" | "permissions"; "args": Schemas["JsonObject"]; "session_id"?: (Schemas["Id"] | null); "expected_version"?: number });

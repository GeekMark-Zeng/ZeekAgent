// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type StdioConnectionConfig = ({ "transport": "stdio"; "command": string; "args"?: Array<string>; "env"?: { [key: string]: string }; "cwd"?: string; "execution_mode": Schemas["ExecutionMode"]; "trusted_host"?: boolean; "workspace_access"?: "workspace_readonly" | "workspace_full"; "network_targets"?: Array<Schemas["NetworkTarget"]> });

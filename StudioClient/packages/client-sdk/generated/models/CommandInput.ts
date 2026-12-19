// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type CommandInput = { "input_paths"?: Array<string>; "command"?: (string | null); "program"?: (string | null); "argv"?: Array<string>; "cwd"?: string; "shell"?: "default" | "powershell" | "cmd" | "bash" | "sh"; "timeout_seconds"?: (number | null) };

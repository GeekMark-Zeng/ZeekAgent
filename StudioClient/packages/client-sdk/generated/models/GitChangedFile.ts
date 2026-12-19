// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type GitChangedFile = { "path": string; "area": "staged" | "unstaged" | "untracked" | "conflicted"; "status": string; "added_lines"?: (number | null); "deleted_lines"?: (number | null); "binary"?: boolean };

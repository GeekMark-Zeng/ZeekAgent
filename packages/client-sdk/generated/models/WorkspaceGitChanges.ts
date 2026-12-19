// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WorkspaceGitChanges = { "workspace_id": string; "state": "ready" | "not_repository"; "branch"?: (string | null); "head"?: (string | null); "revision"?: (string | null); "files"?: Array<Schemas["GitChangedFile"]>; "total"?: number; "next_offset"?: (number | null); "checked_at": string };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type GitOperationCreate = ({ "action": "commit" | "push" | "pull"; "target": string; "branch": string; "expected_head": string; "message"?: string; "remote"?: string; "force"?: boolean });

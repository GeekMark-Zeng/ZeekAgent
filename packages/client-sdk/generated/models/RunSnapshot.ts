// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RunSnapshot = { "snapshot_version": number; "snapshot_cursor": Schemas["Cursor"]; "run": Schemas["Run"]; "messages": Array<Schemas["Message"]>; "approvals": Array<Schemas["Approval"]>; "invocations": Array<Schemas["Invocation"]>; "checkpoint_sync": "unverified" | "confirmed" | "mismatch"; "page_links": { [key: string]: string }; "questions": Array<Schemas["RunQuestion"]>; "inputs": Array<Schemas["RunInput"]>; [key: string]: unknown };

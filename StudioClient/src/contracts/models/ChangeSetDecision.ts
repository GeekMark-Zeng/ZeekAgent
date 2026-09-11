// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ChangeSetDecision = { "expected_version": number; "changeset_digest": string; "decision": "accept" | "reject"; "selection": Schemas["FileSelection"] };

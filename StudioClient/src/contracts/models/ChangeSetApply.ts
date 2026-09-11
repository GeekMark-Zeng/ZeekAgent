// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ChangeSetApply = { "expected_version": number; "changeset_digest": string; "selection": Schemas["FileSelection"]; "expected_target_states": { [key: string]: (Schemas["FileState"] | null) } };

// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ProviderScopePreview = { "provider_id": string; "source_scope": Schemas["WriteScope"]; "target_scope": Schemas["WriteScope"]; "digest": string; "credential_copies"?: Array<string>; "session_ids"?: Array<string>; "configuration_paths"?: Array<string>; "blockers"?: Array<string> };

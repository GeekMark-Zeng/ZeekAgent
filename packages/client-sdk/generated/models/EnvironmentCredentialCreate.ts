// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type EnvironmentCredentialCreate = { "source": "env"; "kind": Schemas["CredentialKind"]; "write_scope": Schemas["WriteScope"]; "label"?: string; "env_var": string };

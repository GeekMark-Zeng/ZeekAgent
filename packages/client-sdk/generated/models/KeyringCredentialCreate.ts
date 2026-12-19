// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type KeyringCredentialCreate = { "source": "system_keyring"; "kind": Schemas["CredentialKind"]; "write_scope": Schemas["WriteScope"]; "label"?: string; "secret": (string | Schemas["OAuthTokenValue"]) };

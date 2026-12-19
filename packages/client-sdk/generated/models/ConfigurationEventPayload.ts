// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ConfigurationEventPayload = { "workspace_ids"?: Array<Schemas["Id"]>; "resource_id": Schemas["Id"]; "resource_kind": string; "version": number; "config_digest": Schemas["Digest"]; [key: string]: unknown };

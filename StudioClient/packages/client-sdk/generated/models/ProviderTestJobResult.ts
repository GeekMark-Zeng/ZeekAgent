// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ProviderTestJobResult = { "kind": "provider_test"; "provider_id": Schemas["Id"]; "test_kind": "chat" | "embedding"; "valid": boolean; "diagnostics": Array<Schemas["Diagnostic"]>; "usage": Schemas["Usage"]; [key: string]: unknown };

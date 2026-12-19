// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ModelDiscoveryJobResult = { "kind": "model_discovery"; "provider_id": Schemas["Id"]; "models": Array<Schemas["DiscoveredModel"]>; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

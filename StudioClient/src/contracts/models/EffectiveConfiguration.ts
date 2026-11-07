// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type EffectiveConfiguration = { "version": number; "config_digest": string; "effective": { [key: string]: Schemas["JsonValue"] }; "source_layers": Array<Schemas["ResourceSource"]>; "diagnostics": Array<Schemas["Diagnostic"]>; "inherited"?: { [key: string]: Schemas["JsonValue"] }; "overrides"?: { [key: string]: Schemas["JsonValue"] } };

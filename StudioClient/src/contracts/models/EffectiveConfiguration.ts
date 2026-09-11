// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type EffectiveConfiguration = { "version": number; "config_digest": Schemas["Digest"]; "effective": Schemas["JsonObject"]; "source_layers": Array<Schemas["ResourceSource"]>; "diagnostics": Array<Schemas["Diagnostic"]>; [key: string]: unknown };

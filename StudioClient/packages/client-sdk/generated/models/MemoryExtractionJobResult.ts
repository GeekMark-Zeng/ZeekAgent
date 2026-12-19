// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type MemoryExtractionJobResult = { "kind": "memory_extraction"; "memory_ids": Array<Schemas["Id"]>; "source_digest": Schemas["Digest"]; "usage"?: Schemas["Usage"]; "diagnostics"?: Array<Schemas["Diagnostic"]>; [key: string]: unknown };

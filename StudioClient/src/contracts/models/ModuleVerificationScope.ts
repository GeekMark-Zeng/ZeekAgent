// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ModuleVerificationScope = { "id": string; "level": "module" | "group" | "overall"; "module_ids": Array<string>; "requirement_ids"?: Array<string>; "relationship_ids"?: Array<string>; "input_paths"?: Array<string>; "check": Schemas["VerificationCheck"] };

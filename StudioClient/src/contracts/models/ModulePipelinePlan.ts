// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type ModulePipelinePlan = { "design_summary": string; "requirements": { [key: string]: unknown }; "modules": Array<Schemas["ModulePlan"]>; "relationships"?: Array<Schemas["ModuleRelationship"]>; "scopes"?: Array<Schemas["ModuleVerificationScope"]>; "non_goals"?: Array<string> };

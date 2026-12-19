// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperJointCheck = { "value_confirmed"?: boolean; "resource_confirmed"?: boolean; "requirement": string; "browser_step": number; "status": "passed" | "failed"; "write": Schemas["HyperServiceExchange"]; "read": Schemas["HyperServiceExchange"] };

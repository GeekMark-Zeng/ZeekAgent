// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type RunAccepted = { "harness_selection_applied"?: boolean; "turn_id": Schemas["Id"]; "run_id": Schemas["Id"]; "status": Schemas["RunStatus"]; "generation": number; "version": number; "links": { [key: string]: string }; [key: string]: unknown };

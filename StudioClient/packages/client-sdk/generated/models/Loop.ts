// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type Loop = { "id": Schemas["Id"]; "counter": string; "entry": string; "back_edge": Schemas["Edge"]; "initial"?: 0; "max_iterations": number; "on_exhausted"?: "pause" };

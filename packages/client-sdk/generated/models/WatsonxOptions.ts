// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type WatsonxOptions = ({ "api_version": string; "project_id"?: (string | null); "space_id"?: (string | null); "mode"?: "foundation" | "deployment"; "auth_mode"?: "iam_api_key" | "bearer"; "iam_url"?: string } & ({ "project_id": string; "space_id"?: null; [key: string]: unknown } | { "space_id": string; "project_id"?: null; [key: string]: unknown }));

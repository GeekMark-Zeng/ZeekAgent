// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type SourceReference = ({ "kind": "local"; "path": string } | { "kind": "git"; "url": string; "ref"?: (string | null) } | { "kind": "artifact"; "artifact_id": Schemas["Id"] });

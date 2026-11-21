// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperBrowserObservation = { "source": Schemas["HyperServiceVersion"]; "service_entry": string; "page_digest": (string | null); "mount": string; "checks": Array<Schemas["HyperJointCheck"]> };

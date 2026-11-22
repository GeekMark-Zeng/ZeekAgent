// Generated from CoreService OpenAPI. Do not edit.
import type { Schemas } from "../models";
export type HyperDependencyChange = { "edge_id": string; "rule_id": string; "required_result": string; "supplier": Schemas["HyperRequirementParticipant"]; "recipient": Schemas["HyperRequirementParticipant"]; "previous_supplier"?: (Schemas["HyperRequirementParticipant"] | null); "previous_edge_id"?: (string | null); "source_report_id": string; "source_report"?: (Schemas["HyperReportReference"] | null) };

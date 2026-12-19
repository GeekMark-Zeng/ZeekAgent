import type { Job } from "../../../packages/client-sdk/generated/models/Job";
import { text } from "../../../packages/client-core/records";

const labels: Record<Job["kind"], string> = {
  workspace_import: "Workspace import",
  workspace_registration: "Workspace registration",
  workspace_export: "Workspace export",
  fork: "Session branch",
  export: "Session export",
  share: "Session sharing",
  installation: "Resource installation",
  git: "Git operation",
  memory_extraction: "Memory extraction",
  mcp_connection: "MCP connection",
  index_rebuild: "Index rebuild",
  provider_test: "Model test",
  model_discovery: "Model discovery",
  workflow_conversion: "Workflow conversion",
  working_copy: "Working copy preparation",
  changeset: "File changes",
  approval_continuation: "Continue after approval",
  hyper_coordination: "HyperAgent coordination",
  hyper_conversation: "HyperAgent conversation",
  hyper_review: "HyperAgent review",
  hyper_experience: "Coordination experience extraction",
  session_title: "Session title",
  session_delete: "Session deletion",
};

export function jobLabel(value: unknown) {
  const kind = text(value, "Background job");
  return Object.hasOwn(labels, kind) ? labels[kind as Job["kind"]] : kind;
}

import { validateBody } from "../settings/schema-tools";
import { record, text, type RecordValue } from "../records";
import support from "../../client-sdk/generated/provider-support.json";
import { cloudIdentityIssues } from "./provider-options";

export const providerProtocols = {
  openai_chat: "OpenAI Chat Completions",
  openai_responses: "OpenAI Responses",
  anthropic_messages: "Anthropic Messages",
  google_genai: "Google Gemini",
  ollama_chat: "Ollama",
  cohere_chat: "Cohere V2",
  contextual_generate: "Contextual Generate",
  runpod_jobs: "RunPod Jobs",
  kinetica_sql: "Kinetica SQLAssist",
  google_vertex: "Vertex Gemini",
  anthropic_vertex: "Vertex Anthropic",
  bedrock_converse: "Bedrock Converse",
  watsonx_chat: "IBM Watsonx",
  oci_chat: "OCI Generative AI",
  oci_deployment: "OCI Model Deployment",
  apple_foundation: "Apple Foundation Models",
  kalibr_router: "Kalibr Router",
  spendguard: "SpendGuard",
};

export const providerSupport: Record<
  string,
  {
    protocols: string[];
    catalogRevision: string;
  }
> = Object.assign(Object.create(null), support);
export function providerWriteScope(provider: RecordValue) {
  const workspaceId = text(record(provider.source).scope_id);
  return workspaceId ? { scope: "workspace", workspace_id: workspaceId } : { scope: "user" };
}
export function providerUsesCredential(definition: RecordValue) {
  if (["apple_foundation", "spendguard"].includes(text(definition.protocol)))
    return false;
  if (record(definition.oci).auth_mode === "profile") return false;
  const mode = text(record(definition.cloud_identity).mode);
  return (
    !mode ||
    [
      "azure_client_secret",
      "google_service_account",
      "aws_keys",
      "databricks_oauth",
    ].includes(mode)
  );
}
export function absoluteIdentityPath(value: string) {
  return /^(?:[A-Za-z]:[\\/]|[\\/]{2}|\/|~[\\/])/.test(value);
}
export function providerDefinitionIssues(definition: RecordValue): string[] {
  return [
    ...new Set([
      ...validateBody("patchProvider", { definition }),
      ...providerIntegrationIssues(definition),
    ]),
  ];
}

export function providerIntegrationIssues(definition: RecordValue): string[] {
  const integration = text(definition.integration_id);
  const issues = cloudIdentityIssues(definition);
  const protocol = text(definition.protocol);
  const metadata = providerSupport[integration];
  if (
    (!integration &&
      !["openai_chat", "openai_responses", "anthropic_messages"].includes(
        protocol,
      )) ||
    (integration && (!metadata || !metadata.protocols.includes(protocol)))
  )
    issues.push(
      "This native protocol requires its matching built-in integration.",
    );
  if (!metadata && definition.sdk_runtime_ref)
    issues.push(
      "Only worker integrations accept a provider SDK runtime reference.",
    );
  for (const path of [
    record(definition.oci).config_file,
    record(definition.cloud_identity).config_path,
    record(definition.cloud_identity).credentials_path,
  ])
    if (typeof path === "string" && path && !absoluteIdentityPath(path))
      issues.push("Identity file paths must be absolute or start with ~/.");
  if (!providerUsesCredential(definition) && definition.credential_ref)
    issues.push("This identity source does not accept a credential reference.");
  if (
    definition.cloud_identity &&
    providerUsesCredential(definition) &&
    !definition.credential_ref
  )
    issues.push("This cloud identity requires a credential reference.");
  const names = Array.isArray(definition.model_profiles)
    ? definition.model_profiles.map((model) => text(record(model).name))
    : [];
  if (
    integration === "azurechatopenai" &&
    names.some(
      (name) =>
        /[\s/\\?#%\x00-\x1f]/.test(name) || name === "." || name === "..",
    )
  )
    issues.push("Azure model IDs must be literal deployment names.");
  if (
    definition.bedrock &&
    names.some(
      (name) =>
        !/^[A-Za-z0-9][A-Za-z0-9:/._-]{0,2047}$/.test(name) ||
        name.split("/").some((segment) => segment === "." || segment === ".."),
    )
  )
    issues.push("Bedrock model IDs must be literal model IDs or ARNs.");
  if (
    record(definition.watsonx).mode === "deployment" &&
    names.some(
      (name) =>
        !/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(name) ||
        name === "." ||
        name === "..",
    )
  )
    issues.push("Watsonx deployment IDs must be literal path segments.");
  return [...new Set(issues)];
}

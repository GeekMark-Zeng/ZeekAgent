import { defaultValue } from "../../../packages/client-core/schema-values";
import { schemas } from "../../../packages/client-sdk/generated/schemas";
import { record, text, type RecordValue } from "../../../packages/client-core/records";

export const targetOptions = {
  azure_openai: {
    schema: "AzureOpenAIOptions",
    label: "Azure deployment",
    ids: ["azurechatopenai"],
  },
  shroud: { schema: "ShroudOptions", label: "Shroud gateway", ids: ["1claw"] },
  cloudflare: {
    schema: "CloudflareOptions",
    label: "Cloudflare account",
    ids: ["chatcloudflareworkersai"],
  },
  abso: { schema: "AbsoOptions", label: "Abso routing", ids: ["chatabso"] },
  vertex: {
    schema: "VertexOptions",
    label: "Vertex target",
    ids: ["chatvertexai", "chatanthropicvertex"],
  },
  bedrock: {
    schema: "BedrockOptions",
    label: "Bedrock target",
    ids: ["chatbedrock"],
  },
  watsonx: {
    schema: "WatsonxOptions",
    label: "Watsonx target",
    ids: ["chatwatsonx"],
  },
  oci: {
    schema: "OCIOptions",
    label: "OCI target",
    ids: ["chatocigenerativeai", "chatocimodeldeployment"],
  },
  kalibr: {
    schema: "KalibrOptions",
    label: "Kalibr routing",
    ids: ["chatkalibr"],
  },
  spendguard: {
    schema: "SpendGuardOptions",
    label: "SpendGuard routing",
    ids: ["spendguardchatmodel"],
  },
};
export const targetKeys = Object.keys(targetOptions);
export function optionForIntegration(id: string) {
  return Object.entries(targetOptions).find(([, option]) =>
    option.ids.includes(id),
  );
}
export function initialTargetOptions(id: string): RecordValue {
  const match = optionForIntegration(id);
  if (!match) return {};
  const [key, option] = match;
  // The form shows every field; the generated validator enforces Watsonx's
  // mutually exclusive project/space selection when it is submitted.
  const { oneOf: _choices, ...schema } = record(schemas[option.schema]);
  return { [key]: defaultValue(schema) };
}
export function modelIdentityHint(definition: RecordValue) {
  const id = text(definition.integration_id);
  if (
    ["azurechatopenai", "chatrunpod", "chatdatabricks"].includes(id) ||
    (id === "chatwatsonx" && record(definition.watsonx).mode === "deployment")
  )
    return "Enter the deployed endpoint or deployment ID as the model ID.";
  if (["chatvertexai", "chatanthropicvertex"].includes(id))
    return "Enter a publisher model ID; project and region are configured separately.";
  if (id === "chatbedrock")
    return "Enter the explicit Bedrock model ID or inference profile ARN.";
  if (id.startsWith("chatoci"))
    return "Enter the configured OCI model ID; identity and compartment are configured separately.";
  if (id === "chatapplefoundationmodels")
    return "Apple exposes the local system model. A supported Mac and SDK are required.";
  return "Declare the model limits and capabilities for your endpoint; discovery does not verify them.";
}
export function supportsModelDiscovery(definition: RecordValue) {
  if (text(definition.integration_id) === "azurechatopenai") return false;
  if (
    [
      "contextual_generate",
      "runpod_jobs",
      "kinetica_sql",
      "google_vertex",
      "anthropic_vertex",
      "bedrock_converse",
      "oci_chat",
      "oci_deployment",
      "kalibr_router",
      "spendguard",
    ].includes(text(definition.protocol))
  )
    return false;
  return !(
    definition.watsonx && record(definition.watsonx).mode === "deployment"
  );
}

export const cloudModes: Record<
  string,
  { label: string; ids: string[]; fields: string[]; required: string[] }
> = Object.assign(Object.create(null), {
  azure_cli: {
    label: "Azure CLI identity",
    ids: ["azurechatopenai", "azureaichatcompletionsmodel"],
    fields: ["tenant_id", "scope", "config_path"],
    required: ["tenant_id"],
  },
  azure_client_secret: {
    label: "Azure client secret",
    ids: ["azurechatopenai", "azureaichatcompletionsmodel"],
    fields: ["tenant_id", "client_id", "scope", "authority"],
    required: ["tenant_id", "client_id"],
  },
  azure_managed_identity: {
    label: "Azure managed identity",
    ids: ["azurechatopenai", "azureaichatcompletionsmodel"],
    fields: ["client_id", "scope"],
    required: [],
  },
  google_adc: {
    label: "Google application default credentials",
    ids: ["chatvertexai", "chatanthropicvertex"],
    fields: ["config_path"],
    required: [],
  },
  google_service_account: {
    label: "Google service account JSON",
    ids: ["chatvertexai", "chatanthropicvertex"],
    fields: [],
    required: [],
  },
  aws_profile: {
    label: "AWS profile or default identity",
    ids: ["chatbedrock"],
    fields: ["profile", "config_path", "credentials_path"],
    required: [],
  },
  aws_keys: {
    label: "AWS access key JSON",
    ids: ["chatbedrock"],
    fields: [],
    required: [],
  },
  databricks_profile: {
    label: "Databricks profile",
    ids: ["chatdatabricks"],
    fields: ["profile", "config_path"],
    required: [],
  },
  databricks_oauth: {
    label: "Databricks OAuth client secret",
    ids: ["chatdatabricks"],
    fields: ["client_id"],
    required: ["client_id"],
  },
});
export function cloudIdentityIssues(
  definition: RecordValue,
  allowMissingRuntime = false,
): string[] {
  if (!definition.cloud_identity) return [];
  const identity = record(definition.cloud_identity);
  const mode = cloudModes[text(identity.mode)];
  if (!mode || !mode.ids.includes(text(definition.integration_id)))
    return ["Cloud identity mode does not match this provider."];
  const errors: string[] = [];
  for (const key of mode.required)
    if (!text(identity[key]).trim())
      errors.push(`Cloud identity requires ${key}.`);
  if (
    Object.keys(identity).some(
      (key) =>
        identity[key] != null &&
        !["mode", "sdk_runtime_ref", ...mode.fields].includes(key),
    )
  )
    errors.push("Cloud identity contains fields unused by this mode.");
  if (
    !identity.sdk_runtime_ref &&
    !definition.sdk_runtime_ref &&
    !allowMissingRuntime
  )
    errors.push(
      "Install or select the authentication SDK before saving this identity.",
    );
  return errors;
}
export function credentialHint(definition: RecordValue) {
  const mode = text(record(definition.cloud_identity).mode);
  if (mode === "google_service_account")
    return "Paste the complete service-account JSON as the credential secret.";
  if (mode === "aws_keys")
    return "Paste JSON containing access_key_id, secret_access_key and an optional session_token.";
  if (mode === "azure_client_secret" || mode === "databricks_oauth")
    return "Use the client secret for the selected cloud identity.";
  if (definition.oci && record(definition.oci).auth_mode !== "profile")
    return "Use the OCI API key or security-token JSON credential required by CoreService.";
  if (definition.watsonx)
    return record(definition.watsonx).auth_mode === "bearer"
      ? "Use an existing IBM Bearer token."
      : "Use the IBM IAM API key; CoreService obtains and refreshes its access token.";
  if (definition.shroud)
    return "Use the Shroud Agent API key, not the upstream provider key.";
  return "Use the credential required by this endpoint.";
}

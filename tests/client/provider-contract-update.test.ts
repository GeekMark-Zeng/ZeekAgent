import { expect, it } from "vitest";
import { validateBody } from "../../packages/client-core/settings/schema-tools";
import { providerProtocols } from "../../packages/client-core/providers/provider-definition";
import spec from "../../contracts/api/openapi/openapi.json";

const runtime = `sdk_${"a".repeat(64)}`;
export const updatedDefinitions = [
  {
    integration_id: "azurechatopenai",
    protocol: "openai_chat",
    azure_openai: { api_version: "2024-10-21" },
  },
  {
    integration_id: "1claw",
    protocol: "openai_chat",
    shroud: { agent_id: "agent", upstream_provider: "openai" },
  },
  {
    integration_id: "chatcloudflareworkersai",
    protocol: "openai_chat",
    sdk_runtime_ref: runtime,
    cloudflare: { account_id: "a".repeat(32) },
  },
  {
    integration_id: "chatabso",
    protocol: "openai_chat",
    sdk_runtime_ref: runtime,
    abso: { fast_model: "fast", slow_model: "slow" },
  },
  ...Object.entries({
    cohere_chat: "chatcohere",
    contextual_generate: "chatcontextual",
    runpod_jobs: "chatrunpod",
    kinetica_sql: "chatkinetica",
  }).map(([protocol, integration_id]) => ({
    protocol,
    integration_id,
    sdk_runtime_ref: runtime,
  })),
  ...["google_vertex", "anthropic_vertex"].map((protocol) => ({
    protocol,
    integration_id:
      protocol === "google_vertex" ? "chatvertexai" : "chatanthropicvertex",
    sdk_runtime_ref: runtime,
    vertex: { project: "project", location: "us-central1", api_version: "v1" },
  })),
  {
    integration_id: "chatbedrock",
    protocol: "bedrock_converse",
    sdk_runtime_ref: runtime,
    bedrock: { region: "us-east-1" },
  },
  {
    integration_id: "chatwatsonx",
    protocol: "watsonx_chat",
    sdk_runtime_ref: runtime,
    watsonx: {
      api_version: "2025-02-11",
      project_id: "project",
      auth_mode: "iam_api_key",
    },
  },
  ...["oci_chat", "oci_deployment"].map((protocol) => ({
    protocol,
    integration_id:
      protocol === "oci_chat"
        ? "chatocigenerativeai"
        : "chatocimodeldeployment",
    sdk_runtime_ref: runtime,
    oci: {
      compartment_id: "ocid1.compartment.example",
      auth_mode: "profile",
      config_file: "C:/identity/config",
    },
    credential_ref: null,
  })),
  {
    integration_id: "chatapplefoundationmodels",
    protocol: "apple_foundation",
    sdk_runtime_ref: runtime,
    base_url: "local://apple-foundation-models",
    credential_ref: null,
  },
  {
    integration_id: "chatkalibr",
    protocol: "kalibr_router",
    sdk_runtime_ref: runtime,
    kalibr: {
      goal: "coding",
      tenant_id: "tenant",
      paths: { fast: "provider/model" },
    },
  },
  {
    integration_id: "spendguardchatmodel",
    protocol: "spendguard",
    sdk_runtime_ref: runtime,
    base_url: "local://spendguard",
    credential_ref: null,
    spendguard: {
      model_ref: "provider/model",
      tenant_id: "tenant",
      socket_path: "C:/sidecar/socket",
      budget_id: "budget",
      window_instance_id: "window",
      unit: {},
      pricing: {},
      claim_amount_atomic: "1",
    },
  },
  {
    integration_id: "azurechatopenai",
    protocol: "openai_chat",
    azure_openai: { api_version: "2024-10-21" },
    cloud_identity: {
      mode: "azure_cli",
      tenant_id: "tenant",
      sdk_runtime_ref: runtime,
    },
    credential_ref: null,
  },
];

it.each(updatedDefinitions)(
  "accepts rc.67 provider configuration: $integration_id / $protocol",
  (definition) => {
    expect(
      validateBody("createProvider", {
        definition: {
          name: "Configured provider",
          base_url: "https://endpoint.example",
          credential_ref: "credential",
          model_profiles: [],
          ...definition,
        },
        write_scope: { scope: "user" },
        enabled: true,
      }),
    ).toEqual([]);
  },
);

it("provides a label for every protocol in the current service contract", () => {
  expect(Object.keys(providerProtocols).sort()).toEqual(
    [
      ...spec.components.schemas.ProviderDefinition.properties.protocol.enum,
    ].sort(),
  );
});

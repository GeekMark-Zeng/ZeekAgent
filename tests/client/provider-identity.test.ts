import { expect, it } from "vitest";
import { providerDefinitionIssues } from "../../packages/client-core/providers/provider-definition";
import type { RecordValue } from "../../packages/client-core/records";

const runtime = `sdk_${"a".repeat(64)}`;

it("reports unsupported identifiers without looking up object prototype properties", () => {
  expect(
    providerDefinitionIssues({
      name: "Unknown",
      protocol: "openai_chat",
      base_url: "https://endpoint.example",
      model_profiles: [],
      integration_id: "toString",
    }),
  ).toContain(
    "This native protocol requires its matching built-in integration.",
  );
  expect(providerDefinitionIssues(definition("constructor"))).toContain(
    "Cloud identity mode does not match this provider.",
  );
});

function definition(mode: string, identity: RecordValue = {}): RecordValue {
  const common = {
    name: "Cloud",
    model_profiles: [],
    base_url: "https://endpoint.example",
  };
  const target = mode.startsWith("azure")
    ? {
        integration_id: "azurechatopenai",
        protocol: "openai_chat",
        azure_openai: { api_version: "2024-10-21" },
      }
    : mode.startsWith("google")
      ? {
          integration_id: "chatvertexai",
          protocol: "google_vertex",
          vertex: { project: "project", location: "us-central1" },
          sdk_runtime_ref: runtime,
        }
      : mode.startsWith("aws")
        ? {
            integration_id: "chatbedrock",
            protocol: "bedrock_converse",
            bedrock: { region: "us-east-1" },
            sdk_runtime_ref: runtime,
          }
        : {
            integration_id: "chatdatabricks",
            protocol: "openai_chat",
            sdk_runtime_ref: runtime,
          };
  const secret = [
    "azure_client_secret",
    "google_service_account",
    "aws_keys",
    "databricks_oauth",
  ].includes(mode);
  return {
    ...common,
    ...target,
    credential_ref: secret ? "credential" : null,
    cloud_identity: { mode, ...identity },
  };
}

it.each([
  ["azure_cli", { tenant_id: "tenant", sdk_runtime_ref: runtime }],
  [
    "azure_client_secret",
    { tenant_id: "tenant", client_id: "client", sdk_runtime_ref: runtime },
  ],
  ["azure_managed_identity", { sdk_runtime_ref: runtime }],
  ["google_adc", { config_path: "~/identity.json" }],
  ["google_service_account", {}],
  [
    "aws_profile",
    {
      profile: "studio",
      config_path: "C:/identity/config",
      credentials_path: "C:/identity/credentials",
    },
  ],
  ["aws_keys", {}],
  ["databricks_profile", { config_path: "/identity/config" }],
  ["databricks_oauth", { client_id: "client" }],
] as [string, RecordValue][])(
  "accepts %s with the correct credential and SDK source",
  (mode, identity) => {
    expect(providerDefinitionIssues(definition(mode, identity))).toEqual([]);
  },
);

it("requires Azure identity fields without asking for an authentication SDK", () => {
  const errors = providerDefinitionIssues(definition("azure_client_secret"));
  expect(providerDefinitionIssues(definition("azure_client_secret", {
    tenant_id: "tenant", client_id: "client",
  }))).toEqual([]);
  expect(errors).toContain("Cloud identity requires tenant_id.");
  expect(errors).toContain("Cloud identity requires client_id.");
});

it("rejects credential mixing and fields unused by the selected identity", () => {
  expect(
    providerDefinitionIssues({
      ...definition("aws_profile", { tenant_id: "unused" }),
      credential_ref: "credential",
    }),
  ).toEqual(
    expect.arrayContaining([
      "This identity source does not accept a credential reference.",
      "Cloud identity contains fields unused by this mode.",
    ]),
  );
  expect(
    providerDefinitionIssues({
      ...definition("aws_keys"),
      credential_ref: null,
    }),
  ).toContain("This cloud identity requires a credential reference.");
});

it.each(["config.json", "./identity/config", "../credentials", "C:identity"])(
  "rejects host-dependent identity path %s",
  (config_path) => {
    expect(
      providerDefinitionIssues(definition("google_adc", { config_path })),
    ).toContain("Identity file paths must be absolute or start with ~/.");
  },
);

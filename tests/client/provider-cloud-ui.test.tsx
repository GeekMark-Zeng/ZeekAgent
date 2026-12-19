// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { ProviderEditorDialog } from "../../apps/studio/src/features/providers/ProviderEditorDialog";
import { ProviderConnection } from "../../apps/studio/src/features/providers/ProviderConnection";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import {
  providerDefinitionIssues,
  providerUsesCredential,
  runtimeInstalls,
} from "../../packages/client-core/providers/provider-definition";
import {
  supportsModelDiscovery,
  targetOptions,
} from "../../packages/client-core/providers/provider-options";
import type { RecordValue } from "../../packages/client-core/records";
const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  desktopAvailable: () => false,
}));
const runtime = vi.hoisted(() => ({ providerRuntime: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../packages/desktop-bridge/provider-runtime-client", () => runtime);
const sdk = `sdk_${"b".repeat(64)}`;
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function create(extra: RecordValue) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const definition: RecordValue = {
    name: "Cloud provider",
    protocol: "openai_chat",
    base_url: "https://endpoint.example",
    model_profiles: [],
    ...extra,
  };
  const context = clientContext({
    serviceConnection: {
      mode: "managed",
      endpoint: "http://localhost:8765",
      data_dir: "C:/isolated",
      log_path: null,
    },
    dialog: {
      operation: "createProvider",
      initial: { definition, write_scope: { scope: "user" }, enabled: true },
    },
  });
  context.api.set(
    "getProviderIntegration",
    { path: { integration_id: String(definition.integration_id) } },
    {
      id: definition.integration_id,
      implementation_status: "available",
      supported_protocols: [definition.protocol],
      constraints: [],
    },
  );
  const mutate = vi
    .spyOn(context.api, "mutate")
    .mockImplementation(async (operation, options) => ({
      status: 200,
      headers: {},
      data:
        operation === "createCredential"
          ? { id: "credential_saved" }
          : { id: "provider_saved", ...(options?.body as object) },
    }));
  runtime.providerRuntime.mockResolvedValue({
    installed: true,
    sdk_runtime_ref: sdk,
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderEditorDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, mutate };
}

it("creates Azure CLI identity with its separate auth SDK and without storing an API key", async () => {
  const { context, mutate } = create({
    integration_id: "azurechatopenai",
    azure_openai: { api_version: "2024-10-21" },
    cloud_identity: { mode: "azure_cli", tenant_id: "tenant" },
  });
  expect(screen.queryByLabelText("API Key")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Connect and install SDK" }),
  );
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalled());
  expect(runtime.providerRuntime).toHaveBeenCalledWith(
    "azureaichatcompletionsmodel",
    "install",
    "",
    expect.any(AbortSignal),
  );
  expect(mutate.mock.calls.map((call) => call[0])).toEqual(["createProvider"]);
  expect(mutate.mock.calls[0][1]?.body).toMatchObject({
    definition: {
      credential_ref: null,
      cloud_identity: { mode: "azure_cli", sdk_runtime_ref: sdk },
    },
  });
  expect(
    (mutate.mock.calls[0][1]?.body as { definition: RecordValue }).definition
      .sdk_runtime_ref,
  ).toBe(sdk);
});

it("encrypts AWS JSON credentials and installs the main SDK before creating a cloud provider", async () => {
  const { context, mutate } = create({
    integration_id: "chatbedrock",
    protocol: "bedrock_converse",
    bedrock: { region: "us-east-1" },
    cloud_identity: { mode: "aws_keys" },
  });
  const secret = '{"access_key_id":"test","secret_access_key":"test-secret"}';
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: secret },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Connect and install SDK" }),
  );
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalled());
  expect(mutate.mock.calls[0]).toEqual([
    "createCredential",
    expect.objectContaining({
      body: expect.objectContaining({ source: "system_keyring", secret }),
    }),
  ]);
  expect(mutate.mock.calls[1][1]?.body).toMatchObject({
    definition: {
      credential_ref: "credential_saved",
      sdk_runtime_ref: sdk,
      cloud_identity: { mode: "aws_keys" },
    },
  });
  expect(JSON.stringify(mutate.mock.calls[1])).not.toContain("test-secret");
});

it("rejects relative OCI identity paths before installation or writes", async () => {
  const { mutate } = create({
    integration_id: "chatocigenerativeai",
    protocol: "oci_chat",
    oci: {
      compartment_id: "compartment",
      auth_mode: "profile",
      config_file: "relative/config",
    },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Connect and install SDK" }),
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Identity file paths must be absolute or start with ~/.",
  );
  expect(runtime.providerRuntime).not.toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
});

it("accepts the local Apple URI and omits credentials without attempting Windows SDK installation", async () => {
  const { context, mutate } = create({
    integration_id: "chatapplefoundationmodels",
    protocol: "apple_foundation",
    base_url: "local://apple-foundation-models",
    sdk_runtime_ref: sdk,
  });
  expect(screen.queryByLabelText("API Key")).toBeNull();
  expect(
    screen.queryByText(
      "Connecting installs or reuses the locked SDK in the built-in service. You can cancel while it installs.",
    ),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Connect provider" }));
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalled());
  expect(runtime.providerRuntime).not.toHaveBeenCalled();
  expect(mutate.mock.calls[0][1]?.body).toMatchObject({
    definition: {
      credential_ref: null,
      base_url: "local://apple-foundation-models",
    },
  });
  expect(supportsModelDiscovery({ protocol: "apple_foundation" })).toBe(true);
});

it("exposes Watsonx target fields and preserves them when editing a connection", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const definition = {
    name: "IBM",
    protocol: "watsonx_chat",
    integration_id: "chatwatsonx",
    sdk_runtime_ref: sdk,
    base_url: "https://endpoint.example",
    model_profiles: [],
    watsonx: {
      api_version: "2025-02-11",
      project_id: "project",
      auth_mode: "iam_api_key",
    },
  };
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { id: "provider", version: 4, definition },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <ProviderConnection
          provider={{ id: "provider", version: 3, definition }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.change(screen.getByLabelText("Api version"), {
    target: { value: "2025-04-01" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save connection" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "patchProvider",
      expect.objectContaining({
        headers: { "If-Match": '"3"' },
        body: {
          definition: {
            ...definition,
            watsonx: { ...definition.watsonx, api_version: "2025-04-01" },
          },
        },
      }),
    ),
  );
});

it("covers every new target option and enforces identity mode boundaries", () => {
  expect(Object.keys(targetOptions)).toEqual(
    expect.arrayContaining([
      "azure_openai",
      "shroud",
      "cloudflare",
      "abso",
      "vertex",
      "bedrock",
      "watsonx",
      "oci",
      "kalibr",
      "spendguard",
    ]),
  );
  expect(
    providerUsesCredential({ cloud_identity: { mode: "google_adc" } }),
  ).toBe(false);
  expect(
    providerUsesCredential({
      cloud_identity: { mode: "google_service_account" },
    }),
  ).toBe(true);
  expect(runtimeInstalls({ integration_id: "chatwatsonx" }, false)).toEqual([]);
  expect(
    providerDefinitionIssues({
      name: "Invalid",
      protocol: "openai_chat",
      model_profiles: [],
      base_url: "https://example.com",
      cloud_identity: { mode: "aws_profile" },
    }),
  ).toContain("Cloud identity mode does not match this provider.");
  for (const protocol of [
    "google_vertex",
    "anthropic_vertex",
    "bedrock_converse",
    "runpod_jobs",
    "contextual_generate",
    "kinetica_sql",
    "spendguard",
  ])
    expect(supportsModelDiscovery({ protocol })).toBe(false);
});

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
import { adapterReport } from "./helpers/provider-report";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import {
  providerDefinitionIssues,
  providerUsesCredential,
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
  runtime.providerRuntime.mockImplementation(async (id) => adapterReport(id));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderEditorDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, mutate };
}

it("declines a restricted Azure login without storing a credential or attempting another mode", async () => {
  const { mutate } = create({
    integration_id: "azurechatopenai",
    azure_openai: { api_version: "2024-10-21" },
    cloud_identity: { mode: "azure_cli", tenant_id: "tenant" },
  });
  expect(screen.queryByLabelText("API Key")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Connect provider" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Azure CLI sign-in is disabled");
  expect(mutate).not.toHaveBeenCalled();
});

it("uses supported managed identity without an SDK or an API key", async () => {
  const { context, mutate } = create({
    integration_id: "azurechatopenai",
    azure_openai: { api_version: "2024-10-21" },
    cloud_identity: { mode: "azure_managed_identity" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Connect provider" }));
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalled());
  expect(mutate.mock.calls.map((item) => item[0])).toEqual(["createProvider"]);
  expect(mutate.mock.calls[0][1]?.body).toMatchObject({
    definition: { credential_ref: null, cloud_identity: { mode: "azure_managed_identity" } },
  });
  expect(JSON.stringify(mutate.mock.calls[0])).not.toContain("sdk_runtime_ref");
});

it("creates protected AWS JSON credentials after local adapter verification", async () => {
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
    screen.getByRole("button", { name: "Connect provider" }),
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
      cloud_identity: { mode: "aws_keys" },
    },
  });
  expect(JSON.stringify(mutate.mock.calls[1])).not.toContain("test-secret");
});

it("rejects relative OCI identity paths before adapter checks or writes", async () => {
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
    screen.getByRole("button", { name: "Connect provider" }),
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Identity file paths must be absolute or start with ~/.",
  );
  expect(runtime.providerRuntime).not.toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
});

it("keeps a historical Apple reference from enabling an unavailable local adapter", async () => {
  const { mutate } = create({
    integration_id: "chatapplefoundationmodels",
    protocol: "apple_foundation",
    base_url: "local://apple-foundation-models",
    sdk_runtime_ref: sdk,
  });
  runtime.providerRuntime.mockResolvedValue(adapterReport("chatapplefoundationmodels", false));
  expect(screen.queryByLabelText("API Key")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Connect provider" }));
  expect((await screen.findByRole("alert")).textContent).toContain("This protocol is unavailable");
  expect(mutate).not.toHaveBeenCalled();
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

it("preserves the selected Azure CLI identity while explaining its local restriction", async () => {
  const { mutate } = create({
    integration_id: "azureaichatcompletionsmodel",
    cloud_identity: { mode: "azure_cli", tenant_id: "fixture-tenant", sdk_runtime_ref: sdk },
  });
  const button = screen.getByRole("button", { name: "Identity source" });
  expect(button.textContent).toContain("Azure CLI identity");
  expect(screen.getByText(/cannot verify the CLI and its modules/)).toBeTruthy();
  fireEvent.click(button);
  const option = await screen.findByRole("option", { name: "Azure CLI identity" });
  expect(option.getAttribute("aria-disabled")).toBe("true");
  expect(option.textContent).toContain("CLI installation unverified");
  expect((screen.getByDisplayValue("fixture-tenant") as HTMLInputElement).readOnly).toBe(true);
  expect(runtime.providerRuntime).not.toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
});

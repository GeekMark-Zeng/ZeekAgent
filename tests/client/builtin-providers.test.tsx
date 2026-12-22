// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { ProviderEditorDialog } from "../../apps/studio/src/features/providers/ProviderEditorDialog";
import { BuiltinProviders } from "../../apps/studio/src/features/providers/BuiltinProviders";
import { ProviderSettings } from "../../apps/studio/src/features/providers/ProviderSettings";
import { ProviderRuntimeSetup } from "../../apps/studio/src/features/providers/ProviderRuntimeSetup";
import { builtinPresets } from "../../packages/client-core/providers/builtin-presets";
import {
  providerDefinitionIssues,
} from "../../packages/client-core/providers/provider-definition";
import { adapterReport } from "./helpers/provider-report";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";

const bridge = vi.hoisted(() => ({
  desktopAvailable: () => false,
  request: vi.fn(),
  openExternal: vi.fn(),
  downloadFile: vi.fn(),
}));
const runtime = vi.hoisted(() => ({ providerRuntime: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../packages/desktop-bridge/provider-runtime-client", () => runtime);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
function integration(id = "chatopenai", available = true) {
  const preset = builtinPresets[id];
  return {
    id,
    name: id,
    implementation_status: available ? "available" : "pending",
    supported_protocols: available ? [preset?.protocol || "openai_chat"] : [],
    default_base_urls: {
      [preset?.protocol || "openai_chat"]:
        preset?.baseUrl || "https://api.example.com/v1",
    },
    constraints: [],
    documentation_url: "https://example.com/docs",
  };
}
function setup(id = "chatopenai", managed = true) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const preset = builtinPresets[id];
  const definition = {
    name: preset.label,
    integration_id: id,
    protocol: preset.protocol,
    base_url: preset.baseUrl || "https://api.example.com/v1",
    model_profiles: [],
  };
  const context = clientContext({
    serviceConnection: {
      mode: managed ? "managed" : "external",
      endpoint: "http://localhost:8765",
      data_dir: managed ? "C:/isolated" : null,
      log_path: null,
    },
    dialog: {
      operation: "createProvider",
      initial: { definition, write_scope: { scope: "user" }, enabled: true },
      onSuccess: vi.fn(),
    },
  });
  context.api.set(
    "getProviderIntegration",
    { path: { integration_id: id } },
    integration(id),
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
  runtime.providerRuntime.mockImplementation(async (key) => adapterReport(key));
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderEditorDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "test-api-key" },
  });
  return { context, mutate, definition, ...view };
}
it("creates a provider without inventing a model or SDK installation", async () => {
  const { context, mutate, definition } = setup();
  expect(screen.queryByText(/install SDK/i)).toBeNull();
  expect(screen.queryByText("Integration requirements")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Connect provider" }),
  );
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalled());
  expect(mutate.mock.calls.map((call) => call[0])).toEqual([
    "createCredential",
    "createProvider",
  ]);
  expect(mutate.mock.calls[1][1]?.body).toEqual({
    definition: {
      ...definition,
      credential_ref: "credential_saved",
    },
    write_scope: { scope: "user" },
    enabled: true,
  });
  expect(runtime.providerRuntime).toHaveBeenCalledWith(
    "chatopenai",
    expect.any(AbortSignal),
  );
  expect(JSON.stringify(mutate.mock.calls[1])).not.toContain("test-api-key");
});
it("checks the local adapter before saving credentials", async () => {
  const { context, mutate } = setup("chatgroq");
  runtime.providerRuntime.mockImplementation(async () => {
    expect(mutate).not.toHaveBeenCalled();
    return adapterReport("chatgroq");
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Connect provider" }),
  );
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalled());
  expect(runtime.providerRuntime).toHaveBeenCalledWith(
    "chatgroq",
    expect.any(AbortSignal),
  );
  expect(mutate.mock.calls[1][1]?.body).toMatchObject({
    definition: {
      protocol: "openai_chat",
      integration_id: "chatgroq",
    },
  });
});
it("does not write a provider or credential when the local adapter cannot be checked", async () => {
  const { mutate } = setup("chatgroq");
  runtime.providerRuntime.mockRejectedValue(new Error("Local adapter missing"));
  fireEvent.click(
    screen.getByRole("button", { name: "Connect provider" }),
  );
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "Local adapter missing",
  );
  expect(mutate).not.toHaveBeenCalled();
  expect((screen.getByLabelText("API Key") as HTMLInputElement).value).toBe(
    "test-api-key",
  );
});
it("cancels a local adapter check without starting credential creation", async () => {
  const { mutate } = setup("chatgroq");
  runtime.providerRuntime.mockImplementation(
    (_id, signal: AbortSignal) =>
      new Promise((_resolve, reject) =>
        signal.addEventListener("abort", () =>
          reject(new Error("Local adapter check cancelled.")),
        ),
      ),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Connect provider" }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Cancel check" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "Local adapter check cancelled.",
  );
  expect(mutate).not.toHaveBeenCalled();
});
it("uses the external service catalog without launching a local command", async () => {
  const { context, mutate } = setup("chatgroq", false);
  fireEvent.click(screen.getByRole("button", { name: "Connect provider" }));
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalled());
  expect(runtime.providerRuntime).not.toHaveBeenCalled();
  expect(mutate.mock.calls.map((item) => item[0])).toEqual(["createCredential", "createProvider"]);
});

it("does not save a credential when the adapter omits the selected protocol", async () => {
  const { mutate } = setup();
  runtime.providerRuntime.mockResolvedValue({ ...adapterReport("chatopenai"), protocols: [] });
  fireEvent.click(screen.getByRole("button", { name: "Connect provider" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent", "This protocol is unavailable in the built-in service.",
  );
  expect(mutate).not.toHaveBeenCalled();
});

it("does not write across a reconnect to the same service while checking the adapter", async () => {
  const { context, mutate } = setup();
  runtime.providerRuntime.mockImplementation(async () => {
    context.api.clear();
    return adapterReport("chatopenai");
  });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Connect provider" })); });
  expect(mutate).not.toHaveBeenCalled();
  expect(context.closeDialog).not.toHaveBeenCalled();
});
it("rechecks live catalog availability before creating the provider", async () => {
  const { context, mutate } = setup();
  act(() =>
    context.api.set(
      "getProviderIntegration",
      { path: { integration_id: "chatopenai" } },
      integration("chatopenai", false),
    ),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Connect provider" }),
  );
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "The selected built-in integration is unavailable or does not support this protocol.",
  );
  expect(mutate).not.toHaveBeenCalled();
});
it("does not continue provider setup when the service changes during inspection", async () => {
  const { context, mutate, rerender } = setup("chatgroq");
  let finish!: (value: object) => void;
  runtime.providerRuntime.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Connect provider" }),
  );
  rerender(
    <PreferencesProvider>
      <ClientTestContext
        value={{ ...context, endpoint: "http://localhost:9999" }}
      >
        <ProviderEditorDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await act(async () =>
    finish(adapterReport("chatgroq")),
  );
  expect(mutate).not.toHaveBeenCalled();
  expect(context.closeDialog).not.toHaveBeenCalled();
});
it("lists built-ins separately, filters the catalog and prevents pending adapter setup", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  context.api.set(
    "listProviderIntegrations",
    {},
    {
      revision: "dynamic",
      items: [integration(), integration("azurechatopenai", false)],
    },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <BuiltinProviders providers={[]} onConnected={vi.fn()} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Connect provider" }));
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "createProvider",
      initial: expect.objectContaining({
        definition: expect.objectContaining({
          integration_id: "chatopenai",
          model_profiles: [],
        }),
      }),
    }),
  );
  fireEvent.click(screen.getByText("All integrations"));
  fireEvent.change(screen.getByLabelText("Search built-in providers"), {
    target: { value: "azure" },
  });
  expect(
    (
      screen.getByRole("button", {
        name: "Connect provider",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  expect(screen.queryByText("OpenAI")).toBeNull();
});
it("restores discovered candidates from the service cache without probing the provider", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const provider = {
    id: "p1",
    version: 1,
    enabled: true,
    definition: { name: "Local", protocol: "openai_chat", model_profiles: [] },
  };
  context.api.set("listProviders", {}, { items: [provider] });
  context.api.set("getProvider", { path: { provider_id: "p1" } }, provider);
  context.api.set(
    "listProviderModels",
    { path: { provider_id: "p1" } },
    { items: [{ kind: "discovered", name: "cached-model", vision: null }] },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderSettings />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Discover models" }));
  expect(await screen.findByText("cached-model")).toBeTruthy();
  expect(
    bridge.request.mock.calls.some((call) =>
      ["discoverProviderModels", "testProvider"].includes(call[0]),
    ),
  ).toBe(false);
});
it("keeps every reviewed preset valid without treating it as tested or discovered", () => {
  for (const [id, preset] of Object.entries(builtinPresets)) {
    expect(
      providerDefinitionIssues(
        {
          name: preset.label,
          integration_id: id,
          protocol: preset.protocol,
          base_url: preset.baseUrl || "https://example.com",
          model_profiles: [],
        },
      ),
    ).toEqual([]);
  }
});

function inspector() {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext({
    serviceConnection: {
      mode: "managed", endpoint: "http://localhost:8765", data_dir: "C:/isolated", log_path: null,
    },
  });
  const definition = Object.freeze({
    integration_id: "chatgroq", protocol: "openai_chat", sdk_runtime_ref: "sdk_" + "a".repeat(64),
  });
  return render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderRuntimeSetup definition={definition} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}

it("checks the local adapter without replacing a saved runtime or testing an account", async () => {
  runtime.providerRuntime.mockResolvedValue(adapterReport("chatgroq"));
  inspector();
  expect(runtime.providerRuntime).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Check local adapter" }));
  expect((await screen.findByRole("status")).textContent).toContain("Local adapter available");
  expect(runtime.providerRuntime).toHaveBeenCalledWith("chatgroq", expect.any(AbortSignal));
  expect(bridge.request).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: /install|upgrade/i })).toBeNull();
});

it("aborts the local adapter lookup when leaving the connection editor", async () => {
  let complete!: (value: object) => void;
  runtime.providerRuntime.mockImplementation(() => new Promise((resolve) => { complete = resolve; }));
  const { unmount } = inspector();
  fireEvent.click(screen.getByRole("button", { name: "Check local adapter" }));
  const signal = runtime.providerRuntime.mock.calls[0][1] as AbortSignal;
  unmount();
  expect(signal.aborted).toBe(true);
  await act(async () => complete(adapterReport("chatgroq")));
  expect(bridge.request).not.toHaveBeenCalled();
});

it("does not advertise a static model list for any built-in provider", () => {
  for (const preset of Object.values(builtinPresets)) {
    expect(preset).not.toHaveProperty("models");
  }
});

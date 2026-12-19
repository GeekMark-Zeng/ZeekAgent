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
  runtimeInstalls,
} from "../../packages/client-core/providers/provider-definition";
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
  runtime.providerRuntime.mockResolvedValue({
    installed: true,
    sdk_runtime_ref: `sdk_${"b".repeat(64)}`,
    integration_id: id,
  });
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
it("creates a provider without inventing models after installing its SDK", async () => {
  const { context, mutate, definition } = setup();
  expect(
    screen.getByText(
      "SDK included with Studio. First connection prepares it locally without a download.",
    ),
  ).toBeTruthy();
  expect(screen.queryByText("Integration requirements")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Connect and install SDK" }),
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
      sdk_runtime_ref: `sdk_${"b".repeat(64)}`,
    },
    write_scope: { scope: "user" },
    enabled: true,
  });
  expect(runtime.providerRuntime).toHaveBeenCalledWith(
    "chatopenai",
    "install",
    "",
    expect.any(AbortSignal),
  );
  expect(JSON.stringify(mutate.mock.calls[1])).not.toContain("test-api-key");
});
it("installs the SDK before saving credentials and binds its real reference", async () => {
  const { context, mutate } = setup("chatgroq");
  runtime.providerRuntime.mockImplementation(async () => {
    expect(mutate).not.toHaveBeenCalled();
    return { installed: true, sdk_runtime_ref: `sdk_${"c".repeat(64)}` };
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Connect and install SDK" }),
  );
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalled());
  expect(runtime.providerRuntime).toHaveBeenCalledWith(
    "chatgroq",
    "install",
    "",
    expect.any(AbortSignal),
  );
  expect(mutate.mock.calls[1][1]?.body).toMatchObject({
    definition: {
      sdk_runtime_ref: `sdk_${"c".repeat(64)}`,
      protocol: "openai_chat",
      integration_id: "chatgroq",
    },
  });
});
it("does not write a provider or credential when SDK installation fails", async () => {
  const { mutate } = setup("chatgroq");
  runtime.providerRuntime.mockRejectedValue(new Error("SDK network failure"));
  fireEvent.click(
    screen.getByRole("button", { name: "Connect and install SDK" }),
  );
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "SDK network failure",
  );
  expect(mutate).not.toHaveBeenCalled();
  expect((screen.getByLabelText("API Key") as HTMLInputElement).value).toBe(
    "test-api-key",
  );
});
it("cancels dependency installation without starting credential creation", async () => {
  const { mutate } = setup("chatgroq");
  runtime.providerRuntime.mockImplementation(
    (_id, _action, _proxy, signal: AbortSignal) =>
      new Promise((_resolve, reject) =>
        signal.addEventListener("abort", () =>
          reject(new Error("SDK cancelled")),
        ),
      ),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Connect and install SDK" }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Cancel setup" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "SDK cancelled",
  );
  expect(mutate).not.toHaveBeenCalled();
});
it("requires an external runtime reference without installing into the wrong service", async () => {
  const { mutate } = setup("chatgroq", false);
  fireEvent.click(screen.getByRole("button", { name: "Connect provider" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "Install or select the SDK runtime before saving this integration.",
  );
  expect(runtime.providerRuntime).not.toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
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
    screen.getByRole("button", { name: "Connect and install SDK" }),
  );
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "The selected built-in integration is unavailable or does not support this protocol.",
  );
  expect(mutate).not.toHaveBeenCalled();
});
it("does not continue provider setup when the service changes during installation", async () => {
  const { context, mutate, rerender } = setup("chatgroq");
  let finish!: (value: object) => void;
  runtime.providerRuntime.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Connect and install SDK" }),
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
    finish({ installed: true, sdk_runtime_ref: `sdk_${"a".repeat(64)}` }),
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
        true,
      ),
    ).toEqual([]);
  }
});

it("checks the bundled SDK without replacing a different saved runtime reference", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    serviceConnection: {
      mode: "managed",
      endpoint: "http://localhost:8765",
      data_dir: "C:/isolated",
      log_path: null,
    },
  });
  const onReference = vi.fn();
  const installed = {
    installed: true,
    packages: 35,
    sdk_runtime_ref: `sdk_${"b".repeat(64)}`,
  };
  runtime.providerRuntime.mockResolvedValue(installed);
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderRuntimeSetup
          definition={{
            integration_id: "chatgroq",
            sdk_runtime_ref: `sdk_${"a".repeat(64)}`,
          }}
          onReference={onReference}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(runtime.providerRuntime).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Check SDK" }));
  await screen.findByRole("status");
  expect(onReference).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Install SDK" }));
  await waitFor(() =>
    expect(onReference).toHaveBeenCalledWith(installed.sdk_runtime_ref),
  );
});

it("does not apply a late SDK reference after leaving the connection editor", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    serviceConnection: {
      mode: "managed",
      endpoint: "http://localhost:8765",
      data_dir: "C:/isolated",
      log_path: null,
    },
  });
  const onReference = vi.fn();
  let complete!: (value: object) => void;
  runtime.providerRuntime.mockImplementation(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  const { unmount } = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderRuntimeSetup
          definition={{ integration_id: "chatgroq" }}
          onReference={onReference}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Install SDK" }));
  const signal = runtime.providerRuntime.mock.calls[0][3] as AbortSignal;
  unmount();
  expect(signal.aborted).toBe(true);
  await act(async () =>
    complete({ installed: true, sdk_runtime_ref: `sdk_${"b".repeat(64)}` }),
  );
  expect(onReference).not.toHaveBeenCalled();
});

it("does not advertise a static model list for any built-in provider", () => {
  for (const preset of Object.values(builtinPresets)) {
    expect(preset).not.toHaveProperty("models");
  }
});

it("applies a manual SDK upgrade only to the unsaved connection draft", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    serviceConnection: {
      mode: "managed",
      endpoint: "http://localhost:8765",
      data_dir: "C:/isolated",
      log_path: null,
    },
  });
  const original = {
    integration_id: "chatopenai",
    sdk_runtime_ref: `sdk_${"a".repeat(64)}`,
  };
  const onReference = vi.fn();
  runtime.providerRuntime.mockResolvedValue({
    installed: true,
    packages: 30,
    sdk_runtime_ref: `sdk_${"b".repeat(64)}`,
    version: "2.0.0",
  });
  const mutate = vi.spyOn(context.api, "mutate");
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderRuntimeSetup definition={original} onReference={onReference} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Upgrade SDK" }));
  await waitFor(() =>
    expect(onReference).toHaveBeenCalledWith(`sdk_${"b".repeat(64)}`),
  );
  expect(runtime.providerRuntime).toHaveBeenCalledWith(
    "chatopenai",
    "upgrade",
    "",
    expect.any(AbortSignal),
  );
  expect(original.sdk_runtime_ref).toBe(`sdk_${"a".repeat(64)}`);
  expect(mutate).not.toHaveBeenCalled();
});

it("does not schedule an optional SDK migration when editing an existing core connection", () => {
  const definition = {
    integration_id: "chatopenai",
    protocol: "openai_responses",
  };
  expect(runtimeInstalls(definition, true, false)).toEqual([]);
  expect(runtimeInstalls(definition, true)).toEqual([
    { id: "chatopenai", target: "provider" },
  ]);
});

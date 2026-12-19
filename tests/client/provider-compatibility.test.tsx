// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { validateBody } from "../../packages/client-core/settings/schema-tools";
import { ProviderConnection } from "../../apps/studio/src/features/providers/ProviderConnection";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import {
  providerDefinitionIssues,
  runtimeInstalls,
} from "../../packages/client-core/providers/provider-definition";

it.each(["chatqwen", "chatqwq"])(
  "requires the isolated %s runtime even when it uses the same SDK as OpenAI",
  (integration_id) => {
    const value = {
      ...definition,
      integration_id,
      protocol: "openai_chat",
      base_url: "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
      sdk_runtime_ref: null,
    };
    expect(runtimeInstalls(value, true, false)).toEqual([
      { id: integration_id, target: "provider" },
    ]);
    expect(providerDefinitionIssues(value)).toContain(
      "Install or select the SDK runtime before saving this integration.",
    );
  },
);

it("rejects a native protocol paired with a custom integration before sending", () => {
  expect(
    providerDefinitionIssues({ ...definition, integration_id: null }),
  ).toContain(
    "This native protocol requires its matching built-in integration.",
  );
});
it("requires an installed environment for worker integrations", () => {
  expect(
    providerDefinitionIssues({ ...definition, sdk_runtime_ref: null }),
  ).toContain(
    "Install or select the SDK runtime before saving this integration.",
  );
});
it("keeps old custom protocol configurations valid without new fields", () => {
  expect(
    providerDefinitionIssues({
      name: "Custom",
      protocol: "openai_chat",
      base_url: "http://localhost:9000",
      model_profiles: [],
    }),
  ).toEqual([]);
});

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
});
const definition = {
  name: "Gemini",
  protocol: "google_genai",
  integration_id: "chatgooglegenerativeai",
  sdk_runtime_ref: `sdk_${"a".repeat(64)}`,
  base_url: "https://generativelanguage.googleapis.com",
  credential_ref: "credential_test",
  model_profiles: [],
};

function showConnection() {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext({ workspaceId: "ledger" });
  const display = (version: number) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ProviderConnection provider={{
          id: "p1",
          version,
          definition: { ...definition, name: `Gemini ${version}` },
          source: { scope: "workspace_zeek", scope_id: "ledger" },
        }} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(display(1));
  return { context, refresh: (version: number) => view.rerender(display(version)) };
}

it("registers a workspace provider's credential in its own scope", () => {
  const { context } = showConnection();
  fireEvent.click(screen.getByRole("button", { name: "Register credential" }));
  expect(context.openAction).toHaveBeenCalledWith(expect.objectContaining({
    operation: "createCredential",
    initial: expect.objectContaining({ write_scope: { scope: "workspace", workspace_id: "ledger" } }),
  }));
});

it("updates untouched provider fields but retains a dirty draft until discarded", () => {
  const { refresh } = showConnection();
  refresh(2);
  expect(screen.getByDisplayValue("Gemini 2")).toBeTruthy();
  fireEvent.change(screen.getByDisplayValue("Gemini 2"), { target: { value: "Local name" } });
  refresh(3);
  expect(screen.getByDisplayValue("Local name")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Discard changes" }));
  expect(screen.getByDisplayValue("Gemini 3")).toBeTruthy();
});

it("keeps provider edits made while saving and uses the acknowledged version on the next save", async () => {
  showConnection();
  let finish: () => void = () => {};
  bridge.request.mockImplementationOnce(() => new Promise((resolve) => {
    finish = () => resolve({ data: { id: "p1", version: 2, definition: { ...definition, name: "First" } } });
  })).mockResolvedValueOnce({ data: { id: "p1", version: 3, definition: { ...definition, name: "Next" } } });
  const input = screen.getByDisplayValue("Gemini 1") as HTMLInputElement;
  const save = screen.getByRole("button", { name: "Save connection" });
  fireEvent.change(input, { target: { value: "First" } });
  fireEvent.click(save);
  fireEvent.change(input, { target: { value: "Next" } });
  await act(async () => finish());
  expect(input.value).toBe("Next");
  await act(async () => { fireEvent.click(save); });
  expect(bridge.request).toHaveBeenLastCalledWith("patchProvider", expect.objectContaining({
    headers: { "If-Match": '"2"' },
    body: { definition: { ...definition, name: "Next" } },
  }));
});

it("ignores a credential registration returned by a previous connection", async () => {
  const { context } = showConnection();
  fireEvent.click(screen.getByRole("button", { name: "Register credential" }));
  const [dialog] = vi.mocked(context.openAction).mock.calls[0];
  context.api.clear();
  await act(async () => { dialog.onSuccess?.({ id: "stale_credential" }); });
  expect(screen.getByDisplayValue("credential_test")).toBeTruthy();
  expect(context.closeDialog).not.toHaveBeenCalled();
});

it("keeps the provider draft when its save completes on a previous connection", async () => {
  const { context } = showConnection();
  let finish: () => void = () => {};
  bridge.request.mockImplementationOnce(() => new Promise((resolve) => {
    finish = () => resolve({ data: { id: "p1", version: 2, definition } });
  }));
  fireEvent.change(screen.getByDisplayValue("Gemini 1"), { target: { value: "Local name" } });
  fireEvent.click(screen.getByRole("button", { name: "Save connection" }));
  expect(bridge.request).toHaveBeenCalledOnce();
  await act(async () => {
    context.api.clear();
    finish();
  });
  expect(screen.getByDisplayValue("Local name")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Discard changes" })).toBeTruthy();
});
it.each(["google_genai", "ollama_chat"])(
  "accepts the rc.52 %s protocol and immutable SDK reference",
  (protocol) => {
    expect(
      validateBody("createProvider", {
        definition: { ...definition, protocol },
        write_scope: { scope: "user" },
        enabled: true,
      }),
    ).toEqual([]);
  },
);
it("shows and preserves the native protocol and SDK identity while editing an endpoint", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const provider = { id: "p1", version: 3, definition };
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: provider,
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <ProviderConnection provider={provider} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByRole("button", { name: "Protocol" }).textContent,
  ).toContain("Google Gemini");
  const advanced = screen.getByText("Advanced integration").closest("details");
  expect(advanced?.open).toBe(false);
  fireEvent.click(screen.getByText("Advanced integration"));
  expect(
    (
      screen.getByRole("textbox", {
        name: "SDK runtime reference",
      }) as HTMLInputElement
    ).value,
  ).toBe(definition.sdk_runtime_ref);
  fireEvent.change(screen.getByRole("textbox", { name: "Base URL" }), {
    target: { value: "http://127.0.0.1:9000" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save connection" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "patchProvider",
      expect.objectContaining({
        headers: { "If-Match": '"3"' },
        body: {
          definition: { ...definition, base_url: "http://127.0.0.1:9000" },
        },
      }),
    ),
  );
});

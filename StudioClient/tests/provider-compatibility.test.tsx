// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { validateBody } from "../src/contracts/schema-tools";
import { ProviderConnection } from "../src/features/providers/ProviderConnection";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../src/preferences";
import { providerDefinitionIssues } from "../src/features/providers/provider-definition";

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
vi.mock("../src/bridge/channel-client", () => bridge);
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

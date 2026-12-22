// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  openExternal: vi.fn(),
  downloadFile: vi.fn(),
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
import { ProviderSettings } from "../../apps/studio/src/features/providers/ProviderSettings";
import {
  replaceProfile,
  profile,
} from "../../packages/client-core/providers/model-profiles";
import { settingsChanges } from "../../packages/client-core/settings/settings-draft";
import { ClientTestContext, clientContext } from "./client-test-context";
import { translate } from "../../packages/design-system/i18n";
const t = (value: string) => translate(value, "zh-CN");
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});
const definition = {
  name: "Local",
  protocol: "openai_chat",
  base_url: "http://127.0.0.1:9000",
  credential_ref: "credential",
  model_profiles: [
    {
      name: "first",
      context_window_tokens: 9000,
      max_output_tokens: 1000,
      vision: false,
      tool_calling: true,
      structured_output: false,
    },
    {
      name: "second",
      context_window_tokens: 34000,
      max_output_tokens: 2000,
      vision: true,
      tool_calling: true,
      structured_output: true,
    },
  ],
  fallback_model_refs: ["p1/second"],
};

function showConfiguredProvider(extraDefinition: Record<string, unknown> = {}) {
  const provider = {
    id: "p1",
    version: 7,
    definition: { ...definition, ...extraDefinition },
    enabled: true,
    source: { scope: "user_zeek", scope_id: null, writable: true },
  };
  const context = clientContext();
  context.api.set("listProviders", {}, { items: [provider] });
  context.api.set(
    "getProvider",
    { path: { provider_id: provider.id } },
    provider,
  );
  context.api.set(
    "listProviderModels",
    { path: { provider_id: provider.id } },
    { items: [] },
  );
  render(
    <ClientTestContext value={context}>
      <ProviderSettings />
    </ClientTestContext>,
  );
  return context;
}

it("shows a provider catalog conflict and lets the user retry that catalog", async () => {
  const message = "Provider identity changed source roots.";
  const provider = { id: "local", definition, version: 1, enabled: true, source: { scope: "user_zeek" } };
  let recovered = false;
  bridge.request.mockImplementation(async operation => {
    if (operation === "listProviders" && !recovered) throw new Error(message);
    return { status: 200, headers: {}, data: operation === "listProviders"
      ? { items: [provider] } : operation === "getProvider" ? provider : { items: [] } };
  });
  render(<ClientTestContext value={clientContext()}><ProviderSettings /></ClientTestContext>);
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(t(message));
  recovered = true;
  fireEvent.click(within(alert).getByRole("button", { name: t("Retry") }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  fireEvent.click(screen.getByRole("tab", { name: t("Configured providers") }));
  expect(await screen.findByRole("heading", { name: "Local" })).toBeTruthy();
});

it("keeps each model test result inside the model card that started it", async () => {
  const context = showConfiguredProvider();
  for (const name of ["first", "second"])
    context.api.set(
      "getJob",
      { path: { job_id: `test-${name}` } },
      {
        id: `test-${name}`,
        kind: "provider_test",
        status: "succeeded",
        result: { valid: name === "first", diagnostics: [] },
      },
    );
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "testProvider") return {
      status: 202, headers: {}, data: { job_id: `test-${options.body.model_ref.split("/").at(-1)}` },
    };
    const saved = context.api.snapshot(context.api.key(operation, options));
    return { status: 200, headers: {}, data: saved.data ?? { items: [] } };
  });
  const first = screen.getByText("first").closest("article")!;
  const second = screen.getByText("second").closest("article")!;
  fireEvent.click(
    within(first).getByRole("button", { name: t("Test this model") }),
  );
  await waitFor(() =>
    expect(within(first).getByText(t("Available"))).toBeTruthy(),
  );
  expect(within(second).queryByText(t("Model test"))).toBeNull();
  fireEvent.click(
    within(second).getByRole("button", { name: t("Test this model") }),
  );
  await waitFor(() =>
    expect(within(second).getByText(t("Unavailable"))).toBeTruthy(),
  );
  expect(within(first).getByText(t("Available"))).toBeTruthy();
  for (const card of [first, second]) {
    expect(card.querySelector(".job-monitor, .error-panel")).toBeNull();
    expect(within(card).queryByText(t("Job details"))).toBeNull();
  }
});

it("keeps the test button in place and prevents duplicate probes until it settles", async () => {
  const context = showConfiguredProvider();
  const path = { path: { job_id: "busy" } };
  context.api.set("getJob", path, { kind: "provider_test", status: "running" });
  bridge.request.mockImplementation(async (op, options) => ({
    status: op === "testProvider" ? 202 : 200, headers: {},
    data: op === "testProvider" ? { job_id: "busy" }
      : context.api.snapshot(context.api.key(op, options)).data ?? { items: [] },
  }));
  const card = screen.getByText("first").closest("article")!;
  const button = within(card).getByRole("button", { name: t("Test this model") }) as HTMLButtonElement;
  fireEvent.click(button);
  await waitFor(() => expect(button.getAttribute("aria-busy")).toBe("true"));
  expect(button.disabled).toBe(true);
  fireEvent.click(button);
  act(() => context.api.set("getJob", path, {
    kind: "provider_test", status: "succeeded",
    result: { valid: false, diagnostics: [{ message: "Do not show raw output" }] },
  }));
  expect((await within(card).findByText(t("Unavailable"))).closest("button")).toBe(button);
  expect(button.disabled).toBe(false);
  expect(card.textContent).not.toContain("Do not show raw output");
  expect(bridge.request.mock.calls.filter(([op]) => op === "testProvider")).toHaveLength(1);
});

it("refreshes an unreadable result without submitting a second model test", async () => {
  const context = showConfiguredProvider();
  let readable = false;
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "testProvider") return { status: 202, headers: {}, data: { job_id: "pending" } };
    if (operation === "getJob") {
      if (!readable) throw new Error("Status temporarily unavailable");
      return { status: 200, headers: {}, data: { status: "succeeded", result: { valid: true } } };
    }
    const saved = context.api.snapshot(context.api.key(operation, options));
    return { status: 200, headers: {}, data: saved.data ?? { items: [] } };
  });
  const card = within(screen.getByText("first").closest("article")!);
  fireEvent.click(card.getByRole("button", { name: t("Test this model") }));
  const refresh = await card.findByRole("button", { name: t("Refresh") });
  readable = true;
  fireEvent.click(refresh);
  expect(await card.findByText(t("Available"))).toBeTruthy();
  expect(bridge.request.mock.calls.filter(([op]) => op === "testProvider")).toHaveLength(1);
});

it("opens this provider's adapter controls directly from a missing-runtime test result", async () => {
  const reference = "sdk_" + "1".repeat(64);
  const context = showConfiguredProvider({ integration_id: "chatopenai", sdk_runtime_ref: reference });
  context.api.set("getJob", { path: { job_id: "sdk-test" } }, {
    id: "sdk-test", kind: "provider_test", status: "succeeded",
    result: { valid: false, diagnostics: [{
      code: "dependency_unavailable", message: "The configured provider SDK is missing on this service host.",
      details: { reason: "sdk_runtime_not_installed", integration_id: "chatopenai", sdk_runtime_ref: reference },
    }] },
  });
  bridge.request.mockImplementation(async (operation, options) => ({
    status: operation === "testProvider" ? 202 : 200,
    headers: {},
    data: operation === "testProvider" ? { job_id: "sdk-test" }
      : context.api.snapshot(context.api.key(operation, options)).data ?? { items: [] },
  }));
  const card = within(screen.getByText("first").closest("article")!);
  fireEvent.click(card.getByRole("button", { name: t("Test this model") }));
  fireEvent.click(await card.findByRole("button", { name: t("Open adapter settings") }));
  expect(screen.getByRole("tab", { name: t("Connection") }).getAttribute("aria-selected")).toBe("true");
  const details = screen.getByText(t("Advanced integration")).closest("details")!;
  expect(details.open).toBe(true);
  expect(within(details).getByDisplayValue(reference)).toBeTruthy();
});

it("offers direct edit and delete actions without the provider operation menu or scope shortcut", () => {
  const context = showConfiguredProvider();
  const actions = within(
    screen.getByRole("group", { name: t("Provider actions") }),
  );
  expect(actions.getByRole("switch")).toBeTruthy();
  fireEvent.click(actions.getByRole("button", { name: t("Edit provider") }));
  expect(context.openAction).toHaveBeenLastCalledWith(
    expect.objectContaining({
      operation: "patchProvider",
      options: { path: { provider_id: "p1" } },
      onSuccess: expect.any(Function),
    }),
  );
  fireEvent.click(actions.getByRole("button", { name: t("Delete provider") }));
  expect(context.openAction).toHaveBeenLastCalledWith(
    expect.objectContaining({
      operation: "deleteProvider",
      options: { path: { provider_id: "p1" } },
    }),
  );
  expect(screen.queryByRole("button", { name: t("More actions") })).toBeNull();
  expect(screen.queryByRole("button", { name: t("Change scope") })).toBeNull();
});

it("requires a workspace override before editing an inherited user provider", () => {
  const provider = {
    id: "p1",
    version: 7,
    definition,
    enabled: true,
    source: { scope: "user_zeek", writable: true },
  };
  const context = clientContext({ workspaceId: "project", connected: false });
  context.api.set(
    "listProviders",
    { query: { workspace_id: "project" } },
    { items: [provider] },
  );
  context.api.set("getProvider", { path: { provider_id: "p1" } }, provider);
  render(
    <ClientTestContext value={context}>
      <ProviderSettings />
    </ClientTestContext>,
  );
  const actions = within(
    screen.getByRole("group", { name: t("Provider actions") }),
  );
  expect(actions.getByRole("switch").hasAttribute("disabled")).toBe(true);
  expect(
    actions
      .getByRole("button", { name: t("Edit provider") })
      .hasAttribute("disabled"),
  ).toBe(true);
  expect(
    actions
      .getByRole("button", { name: t("Delete provider") })
      .hasAttribute("disabled"),
  ).toBe(true);
  expect(
    screen
      .getByRole("button", { name: t("Edit first") })
      .hasAttribute("disabled"),
  ).toBe(true);
  fireEvent.click(
    screen.getByRole("button", { name: t("Override in workspace") }),
  );
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "createProvider",
      initial: {
        definition,
        enabled: true,
        write_scope: { scope: "workspace", workspace_id: "project" },
      },
    }),
  );
  expect(bridge.request).not.toHaveBeenCalled();
});

it("keeps only model and connection pages in the provider details", () => {
  showConfiguredProvider();
  expect(screen.getByRole("tab", { name: t("Models") })).toBeTruthy();
  expect(screen.getByRole("tab", { name: t("Connection") })).toBeTruthy();
  expect(screen.queryByRole("tab", { name: t("Fallbacks") })).toBeNull();
  expect(screen.queryByRole("tab", { name: t("Embeddings") })).toBeNull();
});
it("selects a remaining provider after the selected provider is removed", async () => {
  const context = clientContext({ connected: false });
  const first = { id: "p1", version: 1, definition, enabled: true };
  const second = {
    ...first,
    id: "p2",
    definition: { ...definition, name: "OtherProvider" },
  };
  context.api.set(
    "listProviders",
    {},
    { items: [first, second], next_cursor: null },
  );
  context.api.set("getProvider", { path: { provider_id: "p1" } }, first);
  context.api.set("getProvider", { path: { provider_id: "p2" } }, second);
  render(
    <ClientTestContext value={context}>
      <ProviderSettings />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByText("OtherProvider").closest("button")!);
  expect(screen.getByRole("heading", { name: "OtherProvider" })).toBeTruthy();
  act(() =>
    context.api.set("listProviders", {}, { items: [first], next_cursor: null }),
  );
  await waitFor(() =>
    expect(screen.getByRole("heading", { name: "Local" })).toBeTruthy(),
  );
});
it("edits one model in the provider UI while preserving the other models and connection", async () => {
  let provider = {
    id: "p1",
    version: 7,
    definition,
    source: { scope: "user_zeek", writable: true },
    enabled: true,
  };
  const context = clientContext();
  context.api.set("listProviders", {}, { items: [provider] });
  context.api.set("getProvider", { path: { provider_id: "p1" } }, provider);
  bridge.request.mockImplementation(async (operation, args) => {
    if (operation === "patchProvider")
      provider = { ...provider, ...args.body, version: 8 };
    return {
      status: 200,
      headers: { etag: '"8"' },
      data: operation === "listProviders" ? { items: [provider] } : provider,
    };
  });
  render(
    <ClientTestContext value={context}>
      <ProviderSettings />
    </ClientTestContext>,
  );
  fireEvent.click(screen.getByRole("button", { name: t("Edit first") }));
  fireEvent.change(
    screen.getByRole("spinbutton", { name: t("Model output ceiling") }),
    { target: { value: "4096" } },
  );
  fireEvent.click(screen.getByRole("button", { name: t("Save model") }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "patchProvider",
      expect.objectContaining({
        headers: { "If-Match": '"7"' },
        body: {
          definition: {
            ...definition,
            model_profiles: [
              expect.objectContaining({
                name: "first",
                context_window_tokens: 9000,
                max_output_tokens: 4096,
              }),
              definition.model_profiles[1],
            ],
          },
        },
      }),
    ),
  );
  const saved = bridge.request.mock.calls.find(
    ([operation]) => operation === "patchProvider",
  )?.[1].body.definition.model_profiles[0];
  expect(saved).not.toHaveProperty("max_input_tokens");
  expect(saved.context_window_tokens).toBe(9000);
});
it("rejects duplicate model identities before replacing any profile", () => {
  expect(() =>
    replaceProfile(
      definition,
      profile({ ...definition.model_profiles[0], name: "second" }),
      "first",
    ),
  ).toThrow("already contains");
  expect(definition.model_profiles[0].max_output_tokens).toBe(1000);
});
it("rejects duplicate model IDs after trimming whitespace", () => {
  expect(() =>
    replaceProfile(
      definition,
      profile({ ...definition.model_profiles[0], name: " second " }),
      "first",
    ),
  ).toThrow("already contains");
});
it("submits only changed settings groups without losing unrelated memory settings", () => {
  const base = {
    version: 1,
    default_model_ref: "p1/first",
    memory: { automatic_extraction: true, top_k: 8 },
    pipeline: { enabled: true, intent: "auto" },
  };
  expect(
    settingsChanges(base, { ...base, default_model_ref: "p1/second" }),
  ).toEqual({ default_model_ref: "p1/second" });
});

it("preserves provider and model names that happen to match an interface label", () => {
  showConfiguredProvider({
    name: "Settings",
    model_profiles: [{ ...definition.model_profiles[0], name: "Workflows" }],
  });
  expect(screen.getByRole("heading", { name: "Settings" })).toBeTruthy();
  expect(screen.getByRole("button", { name: /Settings/ })).toBeTruthy();
  expect(within(screen.getByRole("article")).getByText("Workflows")).toBeTruthy();
});

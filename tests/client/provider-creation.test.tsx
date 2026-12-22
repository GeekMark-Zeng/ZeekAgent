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
import { ActionDialog } from "../../apps/studio/src/features/shared/ActionDialog";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { ServiceError } from "../../packages/client-sdk/protocol";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});
const initial = {
  definition: {
    name: "Example",
    protocol: "openai_chat",
    base_url: "https://example.com/v1",
    model_profiles: [],
    credential_ref: null,
  },
  write_scope: { scope: "user" },
  enabled: false,
};
function setup(draft: unknown = initial) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const onSuccess = vi.fn();
  const context = clientContext({
    connected: false,
    dialog: { operation: "createProvider", initial: draft, onSuccess },
  });
  const mutate = vi
    .spyOn(context.api, "mutate")
    .mockImplementation(async (operation) => ({
      status: 201,
      headers: {},
      data: {
        id:
          operation === "createCredential" ? "credential_new" : "provider_new",
        status: "available",
      },
    }));
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, mutate, onSuccess, view };
}
it("offers a masked API key input and binds the stored credential when creating a provider", async () => {
  const { context, mutate, onSuccess } = setup();
  const key = screen.getByLabelText("API Key") as HTMLInputElement;
  expect(key.type).toBe("password");
  fireEvent.change(key, { target: { value: "test-provider-key" } });
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  await waitFor(() =>
    expect(onSuccess).toHaveBeenCalledWith(
      expect.objectContaining({ id: "provider_new" }),
    ),
  );
  expect(mutate).toHaveBeenNthCalledWith(
    1,
    "createCredential",
    expect.objectContaining({
      body: {
        source: "system_keyring",
        kind: "provider_api_key",
        write_scope: { scope: "user" },
        secret: "test-provider-key",
      },
    }),
  );
  expect(mutate).toHaveBeenNthCalledWith(
    2,
    "createProvider",
    expect.objectContaining({
      body: {
        ...initial,
        definition: { ...initial.definition, credential_ref: "credential_new" },
      },
    }),
  );
  expect(JSON.stringify(mutate.mock.calls[1])).not.toContain(
    "test-provider-key",
  );
  expect(JSON.stringify(Object.entries(localStorage))).not.toContain(
    "test-provider-key",
  );
  expect(context.closeDialog).toHaveBeenCalled();
});

it("reuses the saved credential and provider idempotency key after provider creation fails", async () => {
  const { mutate, onSuccess } = setup();
  mutate
    .mockResolvedValueOnce({
      status: 201,
      headers: {},
      data: { id: "credential_saved" },
    })
    .mockRejectedValueOnce(new Error("Provider name already exists"))
    .mockResolvedValueOnce({
      status: 201,
      headers: {},
      data: { id: "provider_retry" },
    });
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "retry-test-key" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  await screen.findByText("Provider name already exists");
  expect(screen.queryByLabelText("API Key")).toBeNull();
  expect(
    (screen.getByLabelText("Credential reference") as HTMLInputElement).value,
  ).toBe("credential_saved");
  expect(screen.getByRole("status").textContent).toContain("credential_saved");
  expect(onSuccess).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  await waitFor(() => expect(onSuccess).toHaveBeenCalled());
  expect(mutate.mock.calls.map(([operation]) => operation)).toEqual([
    "createCredential",
    "createProvider",
    "createProvider",
  ]);
  expect(mutate.mock.calls[2][1]).toEqual(mutate.mock.calls[1][1]);
});

it("keeps the credential request id stable when retrying a failed secret write", async () => {
  const { mutate, onSuccess } = setup();
  mutate.mockRejectedValueOnce(new Error("Connection interrupted"));
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "stable-request-key" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  await screen.findByText("Connection interrupted");
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  await waitFor(() => expect(onSuccess).toHaveBeenCalled());
  expect(mutate.mock.calls.map(([operation]) => operation)).toEqual([
    "createCredential",
    "createCredential",
    "createProvider",
  ]);
  expect(mutate.mock.calls[1][1]).toEqual(mutate.mock.calls[0][1]);
});

it("stops on a keyring failure and offers an explicit environment reference instead", async () => {
  const { mutate, onSuccess } = setup();
  mutate.mockRejectedValueOnce(
    new ServiceError({
      code: "system_keyring_unavailable",
      message: "Keyring unavailable",
      retryable: false,
    }),
  );
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "unavailable-key" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  await screen.findByText(
    "System keyring is unavailable. Restore it or choose an environment variable.",
  );
  expect(mutate).toHaveBeenCalledTimes(1);
  expect(onSuccess).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Authentication" }));
  fireEvent.click(screen.getByRole("option", { name: "Environment variable" }));
  fireEvent.change(screen.getByLabelText("Environment variable name"), {
    target: { value: "EXAMPLE_API_KEY" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  await waitFor(() => expect(onSuccess).toHaveBeenCalled());
  expect(mutate.mock.calls[1]).toEqual([
    "createCredential",
    expect.objectContaining({
      body: {
        source: "env",
        kind: "provider_api_key",
        env_var: "EXAMPLE_API_KEY",
        write_scope: { scope: "user" },
      },
    }),
  ]);
});

it.each(["reference", "none"])(
  "creates a provider with %s authentication without writing a secret",
  async (mode) => {
    const { mutate, onSuccess } = setup();
    fireEvent.click(screen.getByRole("button", { name: "Authentication" }));
    fireEvent.click(
      screen.getByRole("option", {
        name:
          mode === "reference" ? "Existing credential" : "No authentication",
      }),
    );
    if (mode === "reference")
      fireEvent.change(screen.getByLabelText("Credential reference"), {
        target: { value: "credential_existing" },
      });
    fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    expect(mutate).toHaveBeenCalledExactlyOnceWith(
      "createProvider",
      expect.objectContaining({
        body: {
          ...initial,
          definition: {
            ...initial.definition,
            credential_ref: mode === "reference" ? "credential_existing" : null,
          },
        },
      }),
    );
  },
);

it("validates model configuration before writing a credential", async () => {
  const { mutate } = setup({
    ...initial,
    definition: {
      ...initial.definition,
      model_profiles: [{ name: "missing-limits" }],
    },
  });
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "never-written" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  expect(screen.getByRole("alert").textContent).toContain("max_output_tokens");
  expect(
    screen.getAllByText(
      "Context and output token limits must be positive whole numbers.",
    ),
  ).toHaveLength(1);
  expect(mutate).not.toHaveBeenCalled();
});

it("does not expose the API key in an unexpected backend error", async () => {
  const { mutate } = setup();
  mutate.mockRejectedValueOnce(new Error("Rejected secret-sensitive-value"));
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "secret-sensitive-value" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toBe("Rejected [redacted]");
  expect(document.body.textContent).not.toContain("secret-sensitive-value");
});

it("keeps every model and the workspace scope when binding a newly stored key", async () => {
  const models = ["first", "second"].map((name) => ({
    name,
    context_window_tokens: 9000,
    max_output_tokens: 1000,
    vision: false,
    tool_calling: true,
    structured_output: false,
  }));
  const draft = {
    ...initial,
    definition: {
      ...initial.definition,
      model_profiles: models,
      fallback_model_refs: ["another-provider/model"],
    },
    write_scope: { scope: "workspace", workspace_id: "workspace_a" },
  };
  const { mutate, onSuccess } = setup(draft);
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "workspace-key" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  await waitFor(() => expect(onSuccess).toHaveBeenCalled());
  expect(mutate.mock.calls[0][1]?.body).toMatchObject({
    write_scope: draft.write_scope,
  });
  expect(mutate.mock.calls[1][1]?.body).toEqual({
    ...draft,
    definition: { ...draft.definition, credential_ref: "credential_new" },
  });
});

it("does not create a provider on a different connection after a late credential response", async () => {
  const { context, mutate, view, onSuccess } = setup();
  let finish!: (value: {
    status: number;
    headers: {};
    data: { id: string };
  }) => void;
  mutate.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "connection-key" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create provider" }));
  view.rerender(
    <PreferencesProvider>
      <ClientTestContext
        value={{ ...context, endpoint: "http://127.0.0.1:9999" }}
      >
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await act(async () =>
    finish({
      status: 201,
      headers: {},
      data: { id: "old_service_credential" },
    }),
  );
  expect(mutate).toHaveBeenCalledTimes(1);
  expect(onSuccess).not.toHaveBeenCalled();
  expect(context.closeDialog).not.toHaveBeenCalled();
  expect(screen.getByRole("alert").textContent).toContain(
    "service connection changed",
  );
  expect(
    (
      screen.getByRole("button", {
        name: "Create provider",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
});

it.each(["new endpoint", "same endpoint, new owner"])(
  "never forwards an unsent credential draft after reconnecting to a %s",
  async (change) => {
    const { context, mutate, view } = setup();
    fireEvent.change(screen.getByLabelText("API Key"), { target: { value: "synthetic-draft" } });
    const next = { ...context };
    if (change === "new endpoint") next.endpoint = "http://127.0.0.1:9999";
    else context.api.clear();
    view.rerender(
      <PreferencesProvider>
        <ClientTestContext value={next}>
          <ActionDialog />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Create provider" })); });
    expect(mutate).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toContain("service connection changed");
  },
);

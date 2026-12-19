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
import { ServiceError } from "../../packages/client-sdk/protocol";
import { RunFailureNotice } from "../../apps/studio/src/features/conversation/RunFailureNotice";
import { translate } from "../../packages/design-system/i18n";
import { ClientTestContext, clientContext } from "./client-test-context";

const provider = {
  id: "provider_one",
  version: 3,
  enabled: false,
  source: { scope: "user_zeek", scope_id: null, writable: true },
  definition: {
    name: "Example",
    protocol: "openai_responses",
    base_url: "https://example.com/v1",
    credential_ref: "credential_saved",
    fallback_model_refs: ["backup/model"],
    embedding_profile: {
      base_url: "https://example.com/v1",
      model: "embedding",
      dimensions: 768,
      credential_ref: "credential_saved",
    },
    model_profiles: [
      {
        name: "model",
        context_window_tokens: 32000,
        max_output_tokens: 4000,
        vision: false,
        tool_calling: true,
        structured_output: true,
      },
    ],
  },
  diagnostics: [],
};

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

it("localizes known credential recovery errors in the failed run notice", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  const reason =
    "The saved credential is missing. Select or add a credential in provider settings.";
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <RunFailureNotice run={{ id: "r1", status: "failed", reason }} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByText(translate(reason, "zh-CN"))).toBeTruthy();
});

function setup(
  operation: "patchProvider" | "deleteProvider" = "patchProvider",
  includeVersion = true,
  projectScope?: string,
) {
  const configured = projectScope
    ? {
        ...provider,
        source: {
          ...provider.source,
          scope: "workspace_zeek",
          scope_id: projectScope,
        },
      }
    : provider;
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    workspaceId: "different-workspace",
    dialog: {
      operation,
      onSuccess: vi.fn(),
      options: {
        path: { provider_id: provider.id },
        headers: includeVersion ? { "If-Match": '"3"' } : undefined,
      },
      ...(operation === "patchProvider"
        ? { initial: { definition: configured.definition, enabled: false } }
        : {}),
    },
  });
  context.api.set(
    "getProvider",
    { path: { provider_id: provider.id } },
    configured,
  );
  context.api.set(
    "listWorkspaces",
    {},
    {
      items: [
        { id: "workspace_a", name: "Workspace A" },
        { id: "workspace_b", name: "Workspace B" },
        { id: "workspace_archived", name: "Archived", archived: true },
      ],
    },
  );
  const session = {
    id: "s1",
    version: 2,
    title: "Mario",
    model_ref: "provider_one/model",
  };
  context.api.set("getSession", { path: { session_id: "s1" } }, session);
  vi.spyOn(context.api, "read").mockImplementation(async (op) =>
    op === "getSession" ? session : configured,
  );
  const mutate = vi
    .spyOn(context.api, "mutate")
    .mockImplementation(async (op) => ({
      status: 200,
      headers: {},
      data: op === "createCredential" ? { id: "credential_new" } : provider,
    }));
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, mutate };
}

it("edits connection fields without exposing internal IDs and preserves model configuration", async () => {
  const { mutate } = setup();
  expect(screen.queryByLabelText("Provider id")).toBeNull();
  expect(screen.queryByLabelText("Current version")).toBeNull();
  expect(
    ((await screen.findByLabelText("Base URL")) as HTMLInputElement).value,
  ).toBe("https://example.com/v1");
  expect(
    screen.getByRole("button", { name: "Authentication" }).textContent,
  ).toContain("Keep current credential");
  fireEvent.change(screen.getByLabelText("Name"), {
    target: { value: "Renamed" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save provider" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchProvider",
      expect.objectContaining({
        path: { provider_id: "provider_one" },
        headers: { "If-Match": '"3"' },
        body: {
          definition: { ...provider.definition, name: "Renamed" },
          enabled: false,
        },
      }),
    ),
  );
});

it("selects a destination from the current scope field before opening guarded migration", async () => {
  const { context, mutate } = setup();
  const scope = await screen.findByRole("button", { name: "Scope" });
  expect(scope.textContent).toContain("User");
  expect(screen.queryByRole("button", { name: "Change scope" })).toBeNull();
  fireEvent.click(scope);
  expect(screen.getByRole("option", { name: "User" })).toBeTruthy();
  expect(screen.getByRole("option", { name: "Workspace A" })).toBeTruthy();
  expect(screen.queryByRole("option", { name: "Archived" })).toBeNull();
  fireEvent.click(screen.getByRole("option", { name: "Workspace B" }));
  expect(context.openAction).toHaveBeenCalledExactlyOnceWith(
    expect.objectContaining({
      operation: "migrateProviderScope",
      options: { path: { provider_id: provider.id } },
      initial: {
        write_scope: { scope: "workspace", workspace_id: "workspace_b" },
      },
      onSuccess: context.dialog?.onSuccess,
    }),
  );
  expect(mutate).not.toHaveBeenCalled();
});

it("separates the user scope from workspaces and keeps the destination search accurate", async () => {
  const { context, mutate } = setup();
  fireEvent.click(await screen.findByRole("button", { name: "Scope" }));
  expect(screen.getByText("User settings")).toBeTruthy();
  expect(screen.getByText("Workspaces")).toBeTruthy();
  expect(
    screen.getByRole("option", { name: "User" }).getAttribute("aria-selected"),
  ).toBe("true");

  fireEvent.change(screen.getByRole("textbox", { name: "Search workspaces" }), {
    target: { value: "Workspace B" },
  });
  expect(screen.queryByRole("option", { name: "User" })).toBeNull();
  expect(screen.queryByText("User settings")).toBeNull();
  expect(
    screen.getAllByRole("option").map((option) => option.textContent),
  ).toEqual(["Workspace B"]);
  expect(screen.getByText("Workspaces")).toBeTruthy();
  expect(context.openAction).not.toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
});

it("keeps the editing draft when scope migration is attempted with unsaved changes", async () => {
  const { context, mutate } = setup();
  fireEvent.change(await screen.findByLabelText("Name"), {
    target: { value: "Unsaved name" },
  });
  const migration = screen.getByRole("button", { name: "Scope" });
  expect(migration.hasAttribute("disabled")).toBe(true);
  fireEvent.click(migration);
  expect(context.openAction).not.toHaveBeenCalled();
  expect((screen.getByLabelText("Name") as HTMLInputElement).value).toBe(
    "Unsaved name",
  );
  expect(mutate).not.toHaveBeenCalled();
});

it("keeps an unsaved authentication draft out of the scope migration flow", async () => {
  const { context, mutate } = setup();
  fireEvent.click(
    await screen.findByRole("button", { name: "Authentication" }),
  );
  fireEvent.click(screen.getByRole("option", { name: "API Key" }));
  fireEvent.change(screen.getByLabelText("API Key"), {
    target: { value: "unsaved-test-key" },
  });
  const migration = screen.getByRole("button", { name: "Scope" });
  expect(migration.hasAttribute("disabled")).toBe(true);
  fireEvent.click(migration);
  expect(context.openAction).not.toHaveBeenCalled();
  expect((screen.getByLabelText("API Key") as HTMLInputElement).value).toBe(
    "unsaved-test-key",
  );
  expect(mutate).not.toHaveBeenCalled();
});

it("shows the actual project scope and can select the user destination", async () => {
  const { context, mutate } = setup("patchProvider", true, "workspace_a");
  const scope = await screen.findByRole("button", { name: "Scope" });
  expect(scope.textContent).toContain("Workspace A");
  fireEvent.click(scope);
  fireEvent.click(screen.getByRole("option", { name: "User" }));
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "migrateProviderScope",
      initial: { write_scope: { scope: "user" } },
    }),
  );
  expect(mutate).not.toHaveBeenCalled();
});

it("does not migrate when the current scope is selected again", async () => {
  const { context, mutate } = setup();
  fireEvent.click(await screen.findByRole("button", { name: "Scope" }));
  fireEvent.click(screen.getByRole("option", { name: "User" }));
  expect(context.openAction).not.toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
});

it("loads additional workspaces from the scope menu without changing the provider", async () => {
  const { context, mutate } = setup();
  act(() =>
    context.api.set(
      "listWorkspaces",
      {},
      {
        items: [{ id: "workspace_a", name: "Workspace A" }],
        next_cursor: "next-page",
      },
    ),
  );
  const list = vi.spyOn(context.api, "list").mockResolvedValue([
    { id: "workspace_a", name: "Workspace A" },
    { id: "workspace_c", name: "Workspace C" },
  ]);
  fireEvent.click(screen.getByRole("button", { name: "Scope" }));
  fireEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(
    await screen.findByRole("option", { name: "Workspace C" }),
  ).toBeTruthy();
  expect(list).toHaveBeenCalledWith("listWorkspaces", {});
  expect(context.openAction).not.toHaveBeenCalled();
  expect(mutate).not.toHaveBeenCalled();
});

it("replaces a missing credential using a masked key and the provider's original scope", async () => {
  const { mutate } = setup();
  fireEvent.click(
    await screen.findByRole("button", { name: "Authentication" }),
  );
  fireEvent.click(screen.getByRole("option", { name: "API Key" }));
  const key = screen.getByLabelText("API Key") as HTMLInputElement;
  expect(key.type).toBe("password");
  fireEvent.change(key, { target: { value: "private-key" } });
  fireEvent.click(screen.getByRole("button", { name: "Save provider" }));
  await waitFor(() => expect(mutate).toHaveBeenCalledTimes(2));
  expect(mutate.mock.calls[0]).toEqual([
    "createCredential",
    expect.objectContaining({
      body: {
        source: "system_keyring",
        kind: "provider_api_key",
        write_scope: { scope: "user" },
        secret: "private-key",
      },
    }),
  ]);
  expect(mutate.mock.calls[1]).toEqual([
    "patchProvider",
    expect.objectContaining({
      body: {
        definition: {
          ...provider.definition,
          credential_ref: "credential_new",
        },
        enabled: false,
      },
    }),
  ]);
  expect(JSON.stringify(mutate.mock.calls[1])).not.toContain("private-key");
});

it("explains provider deletion references and only clears a session selection on explicit action", async () => {
  const { mutate } = setup("deleteProvider");
  mutate.mockRejectedValueOnce(
    new ServiceError({
      code: "dependency_conflict",
      message: "Current resources still reference this provider.",
      retryable: false,
      details: { dependencies: ["session:s1", "configuration:user"] },
    }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Delete provider" }),
  );
  expect(await screen.findByText("Mario")).toBeTruthy();
  expect(screen.getByText("User settings")).toBeTruthy();
  expect(mutate).toHaveBeenCalledTimes(1);
  fireEvent.click(
    screen.getByRole("button", { name: "Clear session model selection" }),
  );
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({
        path: { session_id: "s1" },
        headers: { "If-Match": '"2"' },
        body: { model_ref: null },
      }),
    ),
  );
  expect(
    mutate.mock.calls.filter(([op]) => op === "deleteProvider"),
  ).toHaveLength(1);
});

it("does not clear a session that has switched to another provider", async () => {
  const { context, mutate } = setup("deleteProvider");
  mutate.mockRejectedValueOnce(
    new ServiceError({
      code: "dependency_conflict",
      message: "Current resources still reference this provider.",
      retryable: false,
      details: { dependencies: ["session:s1"] },
    }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Delete provider" }),
  );
  expect(await screen.findByText("Mario")).toBeTruthy();
  vi.mocked(context.api.read).mockResolvedValueOnce({
    id: "s1",
    version: 4,
    model_ref: "different/model",
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Clear session model selection" }),
  );
  await waitFor(() => expect(screen.queryByText("Mario")).toBeNull());
  expect(mutate.mock.calls.map(([operation]) => operation)).toEqual([
    "deleteProvider",
  ]);
});

it("keeps the opened provider revision when background refresh changes its configuration", async () => {
  const { context, mutate } = setup("patchProvider", false);
  act(() =>
    context.api.set(
      "getProvider",
      { path: { provider_id: provider.id } },
      {
        ...provider,
        version: 4,
        definition: {
          ...provider.definition,
          base_url: "https://changed.example/v1",
        },
      },
    ),
  );
  fireEvent.change(screen.getByLabelText("Name"), {
    target: { value: "Renamed" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save provider" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchProvider",
      expect.objectContaining({
        headers: { "If-Match": '"3"' },
        body: {
          definition: { ...provider.definition, name: "Renamed" },
          enabled: false,
        },
      }),
    ),
  );
});

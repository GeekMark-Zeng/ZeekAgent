// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
import { ActionDialog } from "../../apps/studio/src/features/shared/ActionDialog";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { ServiceError } from "../../packages/client-sdk/protocol";

const provider = {
  id: "provider-a",
  version: 3,
  enabled: true,
  source: { scope: "user_zeek", scope_id: null },
  definition: { name: "AIHubMix", model_profiles: [{ name: "model-a" }] },
};
const plan = {
  provider_id: provider.id,
  source_scope: { scope: "user" },
  target_scope: { scope: "workspace", workspace_id: "project-a" },
  digest: "sha256:preview",
  credential_copies: ["credential-a"],
  session_ids: ["session-a"],
  configuration_paths: ["config.yaml"],
  blockers: [],
};
beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockReset();
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});
function show(
  initial?: {
    write_scope: { scope: string; workspace_id?: string };
  },
  projectSource = false,
) {
  const context = clientContext({
    workspaceId: "project-a",
    dialog: {
      operation: "migrateProviderScope",
      initial,
      options: { path: { provider_id: provider.id } },
    },
  });
  context.api.set(
    "getProvider",
    { path: { provider_id: provider.id } },
    projectSource
      ? {
          ...provider,
          source: { scope: "workspace_zeek", scope_id: "project-a" },
        }
      : provider,
  );
  context.api.set(
    "listWorkspaces",
    {},
    {
      items: [
        { id: "project-a", name: "Project A" },
        { id: "project-b", name: "Project B" },
      ],
    },
  );
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "previewProviderScopeMigration")
      return { status: 200, data: plan, headers: {} };
    if (operation === "migrateProviderScope")
      return {
        status: 200,
        headers: {},
        data: {
          provider: {
            ...provider,
            id: "provider-moved",
            source: { scope: "workspace_zeek", scope_id: "project-a" },
          },
          previous_provider_id: provider.id,
          updated_session_ids: ["session-a"],
          copied_credential_ids: ["credential-copy"],
        },
      };
    return { status: 200, data: {}, headers: {} };
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}

it("previews the exact destination chosen in the editor instead of the current workspace", async () => {
  show(
    { write_scope: { scope: "workspace", workspace_id: "project-b" } },
    true,
  );
  expect(
    screen.getByRole("button", { name: "Destination project" }).textContent,
  ).toContain("Project B");
  fireEvent.click(screen.getByRole("button", { name: "Preview migration" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "previewProviderScopeMigration",
      expect.objectContaining({
        body: {
          write_scope: { scope: "workspace", workspace_id: "project-b" },
        },
      }),
    ),
  );
});

it("requires a preview and explicit credential consent before moving scope", async () => {
  const context = show();
  expect(
    screen
      .getByRole("button", { name: "Migrate provider" })
      .hasAttribute("disabled"),
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Preview migration" }));
  const consent = await screen.findByRole("checkbox", {
    name: "Copy the listed credentials to the destination scope",
  });
  expect(
    screen
      .getByRole("button", { name: "Migrate provider" })
      .hasAttribute("disabled"),
  ).toBe(true);
  fireEvent.click(consent);
  fireEvent.click(screen.getByRole("button", { name: "Migrate provider" }));
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalledOnce());
  expect(bridge.request).toHaveBeenCalledWith(
    "migrateProviderScope",
    expect.objectContaining({
      body: {
        write_scope: plan.target_scope,
        preview_digest: plan.digest,
        copy_credentials: true,
      },
      headers: { "If-Match": '"3"' },
      requestId: expect.any(String),
    }),
  );
  expect(context.selectWorkspace).toHaveBeenCalledWith("project-a");
});

it("invalidates the preview and credential consent when the destination changes", async () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "Preview migration" }));
  fireEvent.click(
    await screen.findByRole("checkbox", {
      name: "Copy the listed credentials to the destination scope",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Destination project" }));
  fireEvent.click(screen.getByRole("option", { name: "Project B" }));
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(
    screen
      .getByRole("button", { name: "Migrate provider" })
      .hasAttribute("disabled"),
  ).toBe(true);
  expect(
    bridge.request.mock.calls.filter(([op]) => op === "migrateProviderScope"),
  ).toHaveLength(0);
});

it("reuses the exact request identity and input after an uncertain transport failure", async () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "Preview migration" }));
  fireEvent.click(
    await screen.findByRole("checkbox", {
      name: "Copy the listed credentials to the destination scope",
    }),
  );
  bridge.request.mockRejectedValueOnce(new Error("Connection lost"));
  fireEvent.click(screen.getByRole("button", { name: "Migrate provider" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "Connection lost",
  );
  fireEvent.click(screen.getByRole("button", { name: "Retry migration" }));
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.filter(([op]) => op === "migrateProviderScope"),
    ).toHaveLength(2),
  );
  const attempts = bridge.request.mock.calls.filter(
    ([op]) => op === "migrateProviderScope",
  );
  expect(attempts[1][1]).toEqual(attempts[0][1]);
});

it("restores an unfinished request after reopening even when the source row is unavailable", async () => {
  const context = show();
  fireEvent.click(screen.getByRole("button", { name: "Preview migration" }));
  fireEvent.click(await screen.findByRole("checkbox"));
  bridge.request.mockRejectedValueOnce(new Error("Connection lost"));
  fireEvent.click(screen.getByRole("button", { name: "Migrate provider" }));
  await screen.findByRole("alert");
  const original = bridge.request.mock.calls.find(
    ([op]) => op === "migrateProviderScope",
  )![1];
  cleanup();
  context.api.set("getProvider", { path: { provider_id: provider.id } }, {});
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen
      .getByRole("button", { name: "Preview migration" })
      .hasAttribute("disabled"),
  ).toBe(true);
  expect(
    screen
      .getByRole("button", { name: "Destination project" })
      .hasAttribute("disabled"),
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Retry migration" }));
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalledOnce());
  const retried = bridge.request.mock.calls.filter(
    ([op]) => op === "migrateProviderScope",
  )[1][1];
  expect(retried).toEqual(original);
});

it("requires a fresh preview after the service rejects stale migration inputs", async () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "Preview migration" }));
  fireEvent.click(await screen.findByRole("checkbox"));
  bridge.request.mockRejectedValueOnce(
    new ServiceError({
      code: "version_conflict",
      status: 412,
      retryable: false,
      message: "Migration inputs changed. Preview the migration again.",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Migrate provider" }));
  await screen.findByRole("alert");
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByRole("button", { name: "Retry migration" })).toBeNull();
  expect(
    screen
      .getByRole("button", { name: "Migrate provider" })
      .hasAttribute("disabled"),
  ).toBe(true);
});

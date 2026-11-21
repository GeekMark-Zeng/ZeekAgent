// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspaceScopedSettings } from "../src/features/settings/WorkspaceScopedSettings";
import {
  WorkspaceTargets,
  isOfferedAnswer,
} from "../src/features/hyperagent/WorkspaceTargets";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
const workspace = {
  id: "west",
  name: "project",
  root_path: "C:/west/project",
  version: 4,
  description: "Payment operations",
  aliases: ["Main ledger"],
};

it("edits the registered workspace profile under its displayed version and retains a conflicting draft", async () => {
  const ctx = clientContext({ workspaceId: "west", connected: false });
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  ctx.api.set("getWorkspace", { path: { workspace_id: "west" } }, workspace);
  ctx.api.set(
    "getWorkspaceConfiguration",
    { path: { workspace_id: "west" } },
    { version: 1, effective: {}, overrides: {} },
  );
  bridge.request.mockRejectedValueOnce(
    new Error("Another workspace already uses this alias."),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={ctx}>
        <WorkspaceScopedSettings category="Workspace" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const purpose = screen.getByRole("textbox", {
    name: "Workspace purpose",
  }) as HTMLTextAreaElement;
  const aliases = screen.getByRole("textbox", {
    name: "Confirmed aliases",
  }) as HTMLTextAreaElement;
  expect(purpose.value).toBe("Payment operations");
  expect(aliases.value).toBe("Main ledger");
  fireEvent.change(aliases, { target: { value: "Main ledger\nRefund desk" } });
  fireEvent.click(
    screen.getByRole("button", { name: "Save workspace profile" }),
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Another workspace already uses this alias.",
  );
  expect(aliases.value).toBe("Main ledger\nRefund desk");
  expect(bridge.request).toHaveBeenCalledWith(
    "patchWorkspace",
    expect.objectContaining({
      path: { workspace_id: "west" },
      headers: { "If-Match": '"4"' },
      body: { aliases: ["Main ledger", "Refund desk"] },
    }),
  );
  bridge.request.mockResolvedValueOnce({
    status: 200,
    headers: {},
    data: { ...workspace, version: 5, aliases: ["Main ledger", "Refund ops"] },
  });
  fireEvent.change(aliases, { target: { value: "Main ledger\nRefund ops" } });
  fireEvent.click(
    screen.getByRole("button", { name: "Save workspace profile" }),
  );
  await waitFor(() =>
    expect(
      ctx.api.snapshot(
        ctx.api.key("getWorkspace", { path: { workspace_id: "west" } }),
      ).data,
    ).toMatchObject({ version: 5, aliases: ["Main ledger", "Refund ops"] }),
  );
  fireEvent.change(purpose, { target: { value: "Temporary purpose" } });
  fireEvent.change(purpose, { target: { value: workspace.description } });
  act(() =>
    ctx.api.set(
      "getWorkspace",
      { path: { workspace_id: "west" } },
      {
        ...workspace,
        version: 6,
        description: "Published purpose",
      },
    ),
  );
  await waitFor(() => expect(purpose.value).toBe("Published purpose"));
});

it("shows the offered workspace and opens only its exact matching recent result", async () => {
  const ctx = clientContext({ connected: false });
  const source = {
    id: "report1",
    version: 2,
    kind: "report",
    task_id: "work1",
    digest: "original",
  };
  const activity = {
    ...source,
    workspace_id: "west",
    summary: "Verified refund replay",
    occurred_at: "2026-11-20T09:00:00Z",
  };
  const options = {
    path: { workspace_id: "west" },
    query: { task_id: source.task_id, limit: 50 },
  };
  ctx.api.set("listHyperWorkspaceActivity", options, { items: [activity] });
  const row = {
    id: "choice",
    version: 3,
    state: "needs_choice",
    outcome: "Review refunds",
    candidates: [{ ...workspace, recent_match: source }],
  };
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={ctx}>
        <WorkspaceTargets rows={[row]} enabled choose={() => {}} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByText("Payment operations")).toBeTruthy();
  expect(screen.getByText("Main ledger")).toBeTruthy();
  expect(isOfferedAnswer("\uff2dain   LEDGER", row)).toBe(true);
  expect(isOfferedAnswer("Payment operations", row)).toBe(false);
  fireEvent.click(
    screen.getByRole("button", { name: "Matched recent result" }),
  );
  expect(await screen.findByText("Verified refund replay")).toBeTruthy();
  act(() =>
    ctx.api.set("listHyperWorkspaceActivity", options, {
      items: [
        {
          ...activity,
          id: "next",
          digest: "new",
          summary: "A different report",
        },
      ],
    }),
  );
  expect(
    await screen.findByText("The matched result is no longer available."),
  ).toBeTruthy();
  expect(screen.queryByText("A different report")).toBeNull();
});

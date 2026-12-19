// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { ResourceLibrary } from "../../apps/studio/src/features/shared/ResourceLibrary";
import { SkillStateControl } from "../../apps/studio/src/features/shared/SkillStateControl";
import { act } from "@testing-library/react";
import { scopedAction } from "../../apps/studio/src/features/shared/operation-context";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
const bridge = vi.hoisted(() => ({ request: vi.fn(), openExternal: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
const builtin = {
  id: "builtin-skill",
  version: 3,
  enabled: true,
  source: { scope: "builtin", writable: false },
  definition: {
    name: "zeek-debugging",
    description: "Investigate a defect",
    body: "Read evidence before editing.",
  },
};
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function show() {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  context.api.set(
    "listSkills",
    { query: {} },
    {
      items: [
        {
          ...builtin,
          id: "user-skill",
          definition: { ...builtin.definition, name: "custom-checks" },
          source: { scope: "user", writable: true },
        },
        builtin,
      ],
    },
  );
  context.api.set("getSkill", { path: { skill_id: builtin.id } }, builtin);
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ResourceLibrary kind="skills" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: /zeek-debugging/ }));
  return context;
}

it("keeps builtin definitions read-only while changing enabled with the latest version", async () => {
  const context = show();
  const detail = screen.getByRole("dialog");
  expect(
    (within(detail).getByRole("button", { name: "Edit" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(
    (
      within(detail).getByRole("button", {
        name: "Delete",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  bridge.request.mockImplementation(async (operation, options) => ({
    status: 200,
    headers: {},
    data:
      operation === "patchSkill"
        ? { ...builtin, version: 5, enabled: options.body.enabled }
        : { ...builtin, version: 4 },
  }));
  fireEvent.click(
    within(detail).getByRole("button", { name: "Disable skill" }),
  );
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "patchSkill",
      expect.objectContaining({
        path: { skill_id: builtin.id },
        headers: { "If-Match": '"4"' },
        body: { enabled: false },
      }),
    ),
  );
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith("Skill disabled."),
  );
});

it("does not prefill a forbidden definition in the read-only skill patch action", () => {
  expect(
    scopedAction("patchSkill", { skill_id: builtin.id }, builtin).initial,
  ).toEqual({ enabled: true });
  expect(
    scopedAction("patchSkill", { skill_id: builtin.id }, builtin).lockedFields,
  ).toEqual(["definition"]);
});

it("keeps the skill enabled on a version conflict and does not automatically retry the write", async () => {
  const context = show();
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "patchSkill") throw new Error("Version conflict");
    return { status: 200, headers: {}, data: { ...builtin, version: 4 } };
  });
  fireEvent.click(screen.getByRole("button", { name: "Disable skill" }));
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith("Version conflict"),
  );
  expect(
    bridge.request.mock.calls.filter((call) => call[0] === "patchSkill"),
  ).toHaveLength(1);
  expect(
    (screen.getByRole("button", { name: "Disable skill" }) as HTMLButtonElement)
      .disabled,
  ).toBe(false);
  expect(context.notice).not.toHaveBeenCalledWith("Skill disabled.");
});

it("does not send an old skill update after the service connection changes", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  let finish: (value: unknown) => void = () => {};
  bridge.request.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const view = (endpoint: string) => (
    <PreferencesProvider>
      <ClientTestContext value={{ ...context, endpoint }}>
        <SkillStateControl skill={builtin} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const rendered = render(view("http://127.0.0.1:8765"));
  fireEvent.click(screen.getByRole("button", { name: "Disable skill" }));
  rendered.rerender(view("http://127.0.0.1:9000"));
  await act(async () => finish({ status: 200, headers: {}, data: builtin }));
  expect(bridge.request.mock.calls.map((call) => call[0])).toEqual([
    "getSkill",
  ]);
  expect(context.notice).not.toHaveBeenCalled();
});

it("retains the builtin name when creating an editable override in the selected scope", () => {
  const context = show();
  fireEvent.click(
    screen.getByRole("button", { name: "Create editable override" }),
  );
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "createSkill",
      initial: {
        definition: builtin.definition,
        write_scope: { scope: "user" },
        enabled: true,
      },
    }),
  );
});

it("does not offer deletion of the selected builtin skill in its action menu", () => {
  show();
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: "More actions",
    }),
  );
  expect(screen.queryByRole("menuitem", { name: "Delete Skill" })).toBeNull();
  expect(screen.getByRole("menuitem", { name: "Patch Skill" })).toBeTruthy();
});

it("keeps a skill's own name in the catalog and detail even if it matches a translated command", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  const context = clientContext();
  const skill = { ...builtin, definition: { ...builtin.definition, name: "Workflows" } };
  context.api.set("listSkills", { query: {} }, { items: [skill] });
  context.api.set("getSkill", { path: { skill_id: skill.id } }, skill);
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ResourceLibrary kind="skills" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: /Workflows/ }));
  const detail = screen.getByRole("dialog", { name: "Workflows" });
  expect(within(detail).getByRole("heading", { name: "Workflows" })).toBeTruthy();
});

it("opens the agent's full prompt and raw configuration only from their respective disclosures", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext({ connected: false });
  const agent = {
    id: "agent-1",
    definition: {
      name: "Release helper",
      description: "Check the build.",
      type: "main",
      permission: "workspace_readonly",
      system_prompt: "Read the **release notes** before reviewing.",
    },
  };
  context.api.set("listAgents", { query: {} }, { items: [agent] });
  context.api.set("getAgent", { path: { agent_id: agent.id } }, agent);
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ResourceLibrary kind="agents" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: /Release helper/ }));
  const drawer = screen.getByRole("dialog", { name: "Release helper" });
  expect(within(drawer).getByText("Check the build.")).toBeTruthy();
  expect(drawer.textContent).not.toContain("release notes");
  expect(drawer.textContent).not.toContain("system_prompt");
  expect(within(drawer).getByText("Workspace read-only")).toBeTruthy();
  const prompt = within(drawer).getByText("System prompt");
  fireEvent.click(prompt);
  expect(await within(drawer).findByText("release notes")).toBeTruthy();
  expect(drawer.textContent).not.toContain("system_prompt");
  fireEvent.click(prompt);
  await waitFor(() => expect(drawer.textContent).not.toContain("release notes"));
  fireEvent.click(within(drawer).getByText("Resource details"));
  await waitFor(() => expect(drawer.textContent).toContain("system_prompt"));
});

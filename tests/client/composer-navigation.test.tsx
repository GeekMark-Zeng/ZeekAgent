// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

const commands = [
  {
    id: "command:help",
    name: "help",
    description: "Read built-in command documentation.",
    available: true,
  },
  {
    id: "command:export",
    name: "export",
    description: "Export the conversation.",
    available: false,
  },
];
const skill = {
  id: "skill-quality",
  definition: { name: "quality", description: "Review code quality." },
  source: { qualified_name: "review-tools/quality" },
  enabled: true,
};

function setup({
  draft = false,
  skillFailure = false,
  workspaceId = "workspace-1",
} = {}) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  bridge.request.mockImplementation(async (operation, options) => {
    if (
      (operation === "listSkills" ||
        (operation === "getCatalog" && options?.path?.kind === "skills")) &&
      skillFailure
    )
      throw new Error("Skill catalog unavailable");
    return {
      status: 200,
      headers: {},
      data:
        operation === "getCatalog"
          ? options?.path?.kind === "skills"
            ? {
                items: [
                  {
                    id: skill.id,
                    name: skill.definition.name,
                    description: skill.definition.description,
                    qualified_name: skill.source.qualified_name,
                    available: true,
                  },
                ],
              }
            : {
                items: commands.filter((item) =>
                  item.name.includes(options?.query?.query || ""),
                ),
              }
          : operation === "listSkills"
            ? options?.query?.cursor
              ? {
                  items: [
                    {
                      ...skill,
                      id: "skill-disabled",
                      enabled: false,
                      source: { qualified_name: "user:disabled-skill" },
                      definition: {
                        name: "disabled-skill",
                        description: "Unavailable.",
                      },
                    },
                  ],
                  next_cursor: null,
                  snapshot_cursor: "skills-snapshot",
                }
              : {
                  items: [skill],
                  next_cursor: "skills-page-2",
                  snapshot_cursor: "skills-snapshot",
                }
            : operation === "getWorkspaceAvailability"
              ? { workspace_id: "workspace-1", status: "available" }
              : operation === "createTurn"
                ? { run_id: "run-1" }
                : {},
    };
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Composer
          session={{
            ...(draft ? {} : { id: crypto.randomUUID(), version: 1 }),
            workspace_id: workspaceId,
          }}
          draftKey={crypto.randomUUID()}
          run={{}}
          onRun={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const input = screen.getByRole("textbox") as HTMLTextAreaElement;
  return { input, context };
}

async function open(input: HTMLTextAreaElement) {
  fireEvent.change(input, { target: { value: "/" } });
  return screen.findByRole("option", { name: /quality/ });
}

it("restores a session draft only for the managed data directory it belongs to", () => {
  const session = { id: crypto.randomUUID(), version: 1 };
  function mount(data_dir: string, endpoint: string) {
    const context = clientContext({
      connected: false,
      endpoint,
      serviceConnection: {
        mode: "managed",
        data_dir,
        endpoint,
        log_path: null,
      },
    });
    return render(
      <PreferencesProvider>
        <ClientTestContext value={context}>
          <Composer session={session} run={{}} onRun={vi.fn()} />
        </ClientTestContext>
      </PreferencesProvider>,
    );
  }
  const address = "http://127.0.0.1:8765/";
  let view = mount("C:/studio/first", address);
  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "Unsent note" },
  });
  view.unmount();
  view = mount("C:/studio/second", address);
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe("");
  view.unmount();
  mount("C:/studio/first", "http://127.0.0.1:9800/");
  expect((screen.getByRole("textbox") as HTMLTextAreaElement).value).toBe(
    "Unsent note",
  );
});

it("groups commands and workspace skills, including later pages before a session exists", async () => {
  const { input } = setup({ draft: true });
  await open(input);
  expect(
    within(screen.getByRole("group", { name: "Commands" })).getByRole(
      "option",
      { name: /\/help/ },
    ),
  ).toBeTruthy();
  expect(
    within(screen.getByRole("group", { name: "Skills" })).getByRole("option", {
      name: /quality/,
    }),
  ).toBeTruthy();
  expect(
    await screen.findByRole("option", { name: /disabled-skill/ }),
  ).toHaveProperty("disabled", true);
  expect(bridge.request).toHaveBeenCalledWith(
    "listSkills",
    expect.objectContaining({ query: { workspace_id: "workspace-1" } }),
  );
  expect(bridge.request).toHaveBeenCalledWith(
    "listSkills",
    expect.objectContaining({
      query: {
        workspace_id: "workspace-1",
        cursor: "skills-page-2",
        snapshot_cursor: "skills-snapshot",
      },
    }),
  );
});

it("moves across groups with arrow keys, skips unavailable entries and selects without sending", async () => {
  const { input, context } = setup();
  const skillOption = await open(input);
  const help = screen.getByRole("option", { name: /\/help/ });
  expect(help.getAttribute("aria-selected")).toBe("true");
  fireEvent.keyDown(input, { key: "ArrowDown" });
  expect(skillOption.getAttribute("aria-selected")).toBe("true");
  expect(input.getAttribute("aria-activedescendant")).toBe(skillOption.id);
  fireEvent.keyDown(input, { key: "ArrowDown" });
  expect(help.getAttribute("aria-selected")).toBe("true");
  fireEvent.keyDown(input, { key: "ArrowUp" });
  expect(skillOption.getAttribute("aria-selected")).toBe("true");
  fireEvent.keyDown(input, { key: "Enter" });
  expect(input.value).toBe("");
  expect(
    screen.getByRole("button", { name: "Remove skill quality" }),
  ).toBeTruthy();
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(context.openAction).not.toHaveBeenCalled();
  expect(
    bridge.request.mock.calls.some(([operation]) => operation === "createTurn"),
  ).toBe(false);
});

it("fills a command first and executes it only on a subsequent Enter", async () => {
  const { input, context } = setup();
  await open(input);
  fireEvent.keyDown(input, { key: "Enter" });
  expect(input.value).toBe("/help ");
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(context.openAction).not.toHaveBeenCalled();
  fireEvent.keyDown(input, { key: "Enter" });
  expect(context.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "executeCommand",
      initial: expect.objectContaining({ name: "help" }),
    }),
  );
});

it("sends a selected skill as an explicit task request instead of a system command", async () => {
  const { input, context } = setup();
  fireEvent.click(await open(input));
  fireEvent.change(input, { target: { value: "Review my patch." } });
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Send message" })).toHaveProperty(
      "disabled",
      false,
    ),
  );
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "createTurn",
      expect.objectContaining({
        body: expect.objectContaining({
          input: expect.objectContaining({
            content_blocks: [
              {
                type: "text",
                text: "Review my patch.",
              },
            ],
            selected_skill_ids: ["skill-quality"],
          }),
        }),
      }),
    ),
  );
  expect(context.openAction).not.toHaveBeenCalled();
});

it("keeps task text when choosing a skill and allows removing the tag", async () => {
  const { input } = setup();
  fireEvent.change(input, { target: { value: "Review my patch /quality" } });
  fireEvent.click(await screen.findByRole("option", { name: /quality/ }));
  expect(input.value).toBe("Review my patch ");
  fireEvent.click(screen.getByRole("button", { name: "Remove skill quality" }));
  expect(screen.queryByRole("list", { name: "Selected skills" })).toBeNull();
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Send message" })).toHaveProperty(
      "disabled",
      false,
    ),
  );
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "createTurn",
      expect.objectContaining({
        body: expect.objectContaining({
          input: expect.not.objectContaining({
            selected_skill_ids: expect.anything(),
          }),
        }),
      }),
    ),
  );
});

it("keeps a single tag when the same skill is selected twice", async () => {
  const { input } = setup();
  fireEvent.click(await open(input));
  fireEvent.click(await open(input));
  expect(
    within(screen.getByRole("list", { name: "Selected skills" })).getAllByRole(
      "listitem",
    ),
  ).toHaveLength(1);
});

it("retains the skill and text after a failed send and clears both after retry", async () => {
  const { input, context } = setup();
  const respond = bridge.request.getMockImplementation()!;
  let failed = false;
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "createTurn" && !failed) {
      failed = true;
      throw new Error("Request unavailable");
    }
    return respond(operation, options);
  });
  fireEvent.click(await open(input));
  fireEvent.change(input, { target: { value: "Review the patch." } });
  const send = screen.getByRole("button", { name: "Send message" });
  await waitFor(() => expect(send).toHaveProperty("disabled", false));
  fireEvent.click(send);
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith("Request unavailable"),
  );
  expect(input.value).toBe("Review the patch.");
  expect(
    screen.getByRole("button", { name: "Remove skill quality" }),
  ).toBeTruthy();
  fireEvent.click(send);
  await waitFor(() => expect(input.value).toBe(""));
  expect(screen.queryByRole("list", { name: "Selected skills" })).toBeNull();
  const attempts = bridge.request.mock.calls.filter(
    ([op]) => op === "createTurn",
  );
  expect(attempts).toHaveLength(2);
  expect(attempts[0][1]).toEqual(attempts[1][1]);
  expect(attempts[1][1].body.input.selected_skill_ids).toEqual([
    "skill-quality",
  ]);
});

it("dismisses with Escape and resets the selection when the search changes", async () => {
  const { input } = setup();
  await open(input);
  fireEvent.keyDown(input, { key: "ArrowDown" });
  fireEvent.keyDown(input, { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(input.value).toBe("/");
  fireEvent.change(input, { target: { value: "/help" } });
  const help = await screen.findByRole("option", { name: /\/help/ });
  expect(help.getAttribute("aria-selected")).toBe("true");
  expect(screen.queryByRole("option", { name: /quality/ })).toBeNull();
});

it("does not select or submit while composing text or using Shift+Enter", async () => {
  const { input, context } = setup();
  await open(input);
  fireEvent.keyDown(input, { key: "Enter", isComposing: true });
  fireEvent.keyDown(input, { key: "Enter", keyCode: 229 });
  fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
  expect(input.value).toBe("/");
  expect(screen.getByRole("listbox")).toBeTruthy();
  expect(context.openAction).not.toHaveBeenCalled();
});

it("keeps commands usable when loading skills fails", async () => {
  const { input } = setup({ skillFailure: true });
  fireEvent.change(input, { target: { value: "/" } });
  expect(await screen.findByText("Unable to load skills.")).toBeTruthy();
  fireEvent.keyDown(input, { key: "Enter" });
  expect(input.value).toBe("/help ");
});

it.each(["export", "missing"])(
  "does not submit /%s when no available suggestion can be selected",
  async (query) => {
    const { input, context } = setup();
    await open(input);
    fireEvent.change(input, { target: { value: `/${query}` } });
    await waitFor(() =>
      expect(screen.queryByRole("option", { selected: true })).toBeNull(),
    );
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(input.value).toBe(`/${query}`);
    expect(context.openAction).not.toHaveBeenCalled();
    expect(
      bridge.request.mock.calls.filter(
        ([operation, options]) =>
          operation === "getCatalog" && options?.path?.kind === "skills",
      ),
    ).toHaveLength(1);
  },
);

it.each([false, true])(
  "loads lightweight skill metadata for a draft=%s without a workspace",
  async (draft) => {
    const { input } = setup({ draft, workspaceId: "" });
    await open(input);
    expect(bridge.request).toHaveBeenCalledWith(
      "getCatalog",
      expect.objectContaining({ path: { kind: "skills" } }),
    );
    expect(
      bridge.request.mock.calls.some(
        ([operation]) => operation === "listSkills",
      ),
    ).toBe(false);
  },
);

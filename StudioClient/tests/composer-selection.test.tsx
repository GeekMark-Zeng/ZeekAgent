// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { Composer } from "../src/features/conversation/Composer";
import { PreferencesProvider } from "../src/preferences";
import { useCurrentSession } from "../src/state/queries";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
function Harness({ run = {} }: { run?: Record<string, unknown> }) {
  const session = useCurrentSession();
  const [toolbarTarget, setToolbarTarget] = useState<HTMLDivElement | null>(
    null,
  );
  return (
    <>
      <div className="session-runtime-controls" ref={setToolbarTarget} />
      <Composer
        session={session.row}
        run={run}
        onRun={vi.fn()}
        toolbarTarget={toolbarTarget}
      />
    </>
  );
}
function setup(run: Record<string, unknown> = {}) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const session = {
    id: "s1",
    version: 7,
    mode: "build",
    model_ref: "p1/fast-model",
    workspace_id: "ws_session",
  };
  const context = clientContext({ workspaceId: "ws_other_filter" });
  context.api.set("getSession", { path: { session_id: "s1" } }, session);
  context.api.set(
    "listProviders",
    { query: { workspace_id: "ws_session" } },
    {
      items: [
        {
          id: "p1",
          enabled: true,
          definition: {
            name: "Local models",
            model_profiles: [
              {
                name: "fast-model",
                reasoning: true,
                reasoning_effort: "medium",
                reasoning_effort_levels: ["low", "medium", "high"],
              },
              { name: "code-model", reasoning: false },
            ],
          },
        },
      ],
    },
  );
  context.api.set(
    "listAgents",
    { query: { workspace_id: "ws_session" } },
    {
      items: [
        {
          id: "agent1",
          enabled: true,
          definition: { name: "architect", type: "main" },
        },
      ],
    },
  );
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getSession"
        ? session
        : operation === "getWorkspaceAvailability"
          ? { workspace_id: "ws_session", status: "available" }
          : { run_id: "r1" },
  }));
  const mutate = vi
    .spyOn(context.api, "mutate")
    .mockImplementation(async (_operation, options) => {
      const current = context.api.snapshot(
        context.api.key("getSession", { path: { session_id: "s1" } }),
      ).data as typeof session;
      return {
        status: 200,
        headers: {},
        data: {
          ...current,
          ...(options?.body as object),
          version: current.version + 1,
        },
      };
    });
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Harness run={run} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { ...view, context, session, mutate };
}

it("places agent mode beside permissions and keeps the searchable model selector beside send", async () => {
  const { container, mutate } = setup();
  const toolbar = container.querySelector(".composer-toolbar")!;
  const model = screen.getByRole("button", { name: "Session model" });
  expect(toolbar.contains(model)).toBe(true);
  expect(
    container
      .querySelector(".composer-context")
      ?.contains(screen.getByRole("button", { name: "Agent mode" })),
  ).toBe(true);
  expect(
    toolbar.contains(screen.getByRole("button", { name: "Execution mode" })),
  ).toBe(false);
  expect(toolbar.querySelector(".workspace-chip")).toBeNull();
  expect(
    toolbar.contains(screen.getByRole("button", { name: "Send message" })),
  ).toBe(true);
  fireEvent.click(model);
  fireEvent.change(screen.getByRole("textbox", { name: "Search models" }), {
    target: { value: "code" },
  });
  fireEvent.click(screen.getByRole("option", { name: "code-model" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({
        path: { session_id: "s1" },
        headers: { "If-Match": '"7"' },
        body: { model_ref: "p1/code-model", reasoning_effort: null },
      }),
    ),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "Session model" }).textContent,
    ).toContain("code-model"),
  );
});

it("keeps a draft and waits for the model update before sending with the new selection", async () => {
  const { mutate, session } = setup();
  let finish!: (response: {
    status: number;
    headers: {};
    data: typeof session;
  }) => void;
  mutate.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Keep this draft" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  fireEvent.click(screen.getByRole("option", { name: "code-model" }));
  expect(screen.getByRole("listbox", { name: "Session model" })).toBeTruthy();
  expect(
    screen
      .getByRole("option", { name: "fast-model" })
      .getAttribute("aria-disabled"),
  ).toBe("true");
  fireEvent.click(screen.getByRole("option", { name: "fast-model" }));
  expect(mutate).toHaveBeenCalledTimes(1);
  expect(
    (screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(
    (
      screen.getByRole("button", {
        name: "Session permissions",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Message" }), {
    key: "Enter",
  });
  expect(
    bridge.request.mock.calls.some(([operation]) => operation === "createTurn"),
  ).toBe(false);
  await act(async () =>
    finish({
      status: 200,
      headers: {},
      data: { ...session, model_ref: "p1/code-model", version: 8 },
    }),
  );
  expect(
    (screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement)
      .value,
  ).toBe("Keep this draft");
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "createTurn",
      expect.objectContaining({
        body: expect.objectContaining({ model_ref: "p1/code-model" }),
      }),
    ),
  );
});

it("restores the confirmed selection and reports a rejected settings change", async () => {
  const { mutate, context } = setup();
  mutate.mockRejectedValueOnce(new Error("Session version changed"));
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  fireEvent.click(screen.getByRole("option", { name: "code-model" }));
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith("Session version changed"),
  );
  expect(
    screen.getByRole("button", { name: "Session model" }).textContent,
  ).toContain("fast-model");
  expect(screen.getByRole("listbox", { name: "Session model" })).toBeTruthy();
  expect(
    screen
      .getByRole("option", { name: "fast-model" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  fireEvent.click(screen.getByRole("option", { name: "code-model" }));
  await waitFor(() =>
    expect(
      screen
        .getByRole("option", { name: "code-model" })
        .getAttribute("aria-selected"),
    ).toBe("true"),
  );
  expect(mutate).toHaveBeenCalledTimes(2);
});

it("keeps the model panel open for consecutive model and reasoning changes", async () => {
  const { mutate } = setup();
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  fireEvent.click(screen.getByRole("option", { name: "code-model" }));
  await waitFor(() =>
    expect(
      screen
        .getByRole("option", { name: "code-model" })
        .getAttribute("aria-selected"),
    ).toBe("true"),
  );
  fireEvent.click(screen.getByRole("option", { name: "fast-model" }));
  await waitFor(() =>
    expect(
      screen
        .getByRole("slider", { name: "Reasoning effort" })
        .getAttribute("aria-disabled"),
    ).not.toBe("true"),
  );
  const slider = screen.getByRole("slider", { name: "Reasoning effort" });
  fireEvent.change(slider, { target: { value: "3" } });
  fireEvent.pointerUp(slider);
  await waitFor(() =>
    expect(slider.getAttribute("aria-disabled")).not.toBe("true"),
  );
  expect(screen.getByRole("listbox", { name: "Session model" })).toBeTruthy();
  expect(slider.getAttribute("aria-valuetext")).toBe("High");
  expect(
    mutate.mock.calls.map(([, options]) => [options?.headers, options?.body]),
  ).toEqual([
    [
      { "If-Match": '"7"' },
      { model_ref: "p1/code-model", reasoning_effort: null },
    ],
    [
      { "If-Match": '"8"' },
      { model_ref: "p1/fast-model", reasoning_effort: null },
    ],
    [{ "If-Match": '"9"' }, { reasoning_effort: "high" }],
  ]);
});

it("uses the current session workspace and includes custom main agents", async () => {
  const { context, mutate } = setup();
  context.api.set(
    "listAgents",
    { query: { workspace_id: "ws_other_filter" } },
    {
      items: [
        {
          id: "wrong",
          definition: { name: "other-workspace-agent", type: "main" },
        },
      ],
    },
  );
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  expect(
    screen.queryByRole("option", { name: "other-workspace-agent" }),
  ).toBeNull();
  fireEvent.click(
    within(screen.getByRole("listbox", { name: "Agent mode" })).getByRole(
      "option",
      { name: "architect" },
    ),
  );
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({
        body: { mode: "architect" },
        headers: { "If-Match": '"7"' },
      }),
    ),
  );
});

it("offers UltraBuild and Build while retaining the selected historical Build", async () => {
  const { mutate } = setup();
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  expect(
    within(screen.getByRole("listbox", { name: "Agent mode" })).getByRole(
      "option",
      { name: /UltraBuild/ },
    ),
  ).toBeTruthy();
  expect(
    within(screen.getByRole("listbox", { name: "Agent mode" }))
      .getByRole("option", { name: "Build (legacy)" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  fireEvent.click(
    within(screen.getByRole("listbox", { name: "Agent mode" })).getByRole(
      "option",
      { name: /^Build$/ },
    ),
  );
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({ body: { mode: "deepbuild" } }),
    ),
  );
});

it.each(["running", "paused"])(
  "switches the current task safely while %s through a single handoff",
  async (status) => {
    const { mutate } = setup({
      id: "active-run",
      status,
      generation: 1,
      version: 4,
      mode: "ultrabuild",
    });
    const picker = screen.getByRole("button", { name: "Agent mode" });
    expect((picker as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(picker);
    expect(
      screen.getByText(
        "Switch safely. Following tasks will keep the selected mode.",
      ),
    ).toBeTruthy();
    fireEvent.click(
      within(screen.getByRole("listbox", { name: "Agent mode" })).getByRole(
        "option",
        { name: "Build" },
      ),
    );
    await waitFor(() =>
      expect(mutate).toHaveBeenCalledWith(
        "switchRunMode",
        expect.objectContaining({
          body: {
            target_mode: "deepbuild",
            expected_version: 4,
            expected_generation: 1,
          },
        }),
      ),
    );
    expect(
      mutate.mock.calls.every(([operation]) => operation === "switchRunMode"),
    ).toBe(true);
  },
);

it("hides the legacy builtin from new selections and preserves custom Build overrides", () => {
  const { context, session } = setup();
  act(() => {
    context.api.set(
      "getSession",
      { path: { session_id: "s1" } },
      { ...session, mode: "ultrabuild" },
    );
    context.api.set(
      "listAgents",
      { query: { workspace_id: "ws_session" } },
      {
        items: [
          {
            id: "legacy",
            enabled: true,
            source: { scope: "builtin", qualified_name: "builtin:build" },
            definition: { name: "build", type: "main" },
          },
        ],
      },
    );
  });
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  expect(screen.queryByRole("option", { name: "Build (legacy)" })).toBeNull();
  act(() =>
    context.api.set(
      "listAgents",
      { query: { workspace_id: "ws_session" } },
      {
        items: [
          {
            id: "custom",
            enabled: true,
            source: { scope: "workspace_zeek" },
            definition: {
              name: "build",
              type: "main",
              description: "Workspace implementation policy",
            },
          },
        ],
      },
    ),
  );
  expect(
    within(screen.getByRole("listbox", { name: "Agent mode" })).getByRole(
      "option",
      { name: "build" },
    ),
  ).toBeTruthy();
  expect(screen.getByText("Workspace implementation policy")).toBeTruthy();
});

it("saves the default model as null using the latest session version", async () => {
  const { context, mutate, session } = setup();
  act(() =>
    context.api.set(
      "getSession",
      { path: { session_id: "s1" } },
      { ...session, version: 12 },
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  fireEvent.click(screen.getByRole("option", { name: "Use default model" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({
        body: { model_ref: null, reasoning_effort: null },
        headers: { "If-Match": '"12"' },
      }),
    ),
  );
});

it("changes the current session permission immediately without patching workspace configuration", async () => {
  const { mutate, context, container } = setup();
  const permissions = screen.getByRole("button", {
    name: "Session permissions",
  });
  expect(
    container.querySelector(".composer-context")?.contains(permissions),
  ).toBe(true);
  fireEvent.click(permissions);
  fireEvent.click(screen.getByRole("option", { name: /Full access/ }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({
        path: { session_id: "s1" },
        body: { permission_level: "full" },
      }),
    ),
  );
  expect(
    (
      context.api.snapshot(
        context.api.key("getSession", { path: { session_id: "s1" } }),
      ).data as Record<string, unknown>
    ).permission_level,
  ).toBe("full");
  expect(
    mutate.mock.calls.every(([operation]) => operation === "patchSession"),
  ).toBe(true);
});

it("does not invent a permission choice when an older session omits it", () => {
  setup();
  expect(
    screen.getByRole("button", { name: "Session permissions" }).textContent,
  ).toContain("Choose permissions");
});

it("offers declared reasoning levels inside the model menu and saves only this session", async () => {
  const { mutate } = setup();
  expect(screen.queryByRole("slider", { name: "Reasoning effort" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  const effort = screen.getByRole("slider", { name: "Reasoning effort" });
  expect(effort.getAttribute("max")).toBe("3");
  fireEvent.change(effort, { target: { value: "1" } });
  fireEvent.change(effort, { target: { value: "3" } });
  expect(mutate).not.toHaveBeenCalled();
  expect(effort.getAttribute("aria-valuetext")).toBe("High");
  fireEvent.pointerUp(effort);
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({
        path: { session_id: "s1" },
        body: { reasoning_effort: "high" },
        headers: { "If-Match": '"7"' },
      }),
    ),
  );
  expect(
    mutate.mock.calls.every(([operation]) => operation === "patchSession"),
  ).toBe(true);
  expect(mutate).toHaveBeenCalledTimes(1);
});

it("restores the model reasoning default with an explicit null", async () => {
  const { context, session, mutate } = setup();
  act(() =>
    context.api.set(
      "getSession",
      { path: { session_id: "s1" } },
      { ...session, reasoning_effort: "high" },
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  const effort = screen.getByRole("slider", { name: "Reasoning effort" });
  fireEvent.change(effort, { target: { value: "0" } });
  fireEvent.pointerUp(effort);
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({ body: { reasoning_effort: null } }),
    ),
  );
});

it("keeps reasoning when reselecting the current model", () => {
  const { context, session, mutate } = setup();
  act(() =>
    context.api.set(
      "getSession",
      { path: { session_id: "s1" } },
      { ...session, reasoning_effort: "high" },
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  fireEvent.click(screen.getByRole("option", { name: "fast-model" }));
  expect(mutate).not.toHaveBeenCalled();
  expect(
    screen
      .getByRole("slider", { name: "Reasoning effort" })
      .getAttribute("aria-valuetext"),
  ).toBe("High");
});

it("preserves native keyboard control inside the model reasoning slider", () => {
  setup();
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  const effort = screen.getByRole("slider", { name: "Reasoning effort" });
  effort.focus();
  expect(fireEvent.keyDown(effort, { key: "ArrowDown" })).toBe(true);
  expect(document.activeElement).toBe(effort);
  fireEvent.keyDown(effort, { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "Session model" }),
  );
});

it("offers common slider levels when the model does not declare its supported levels", async () => {
  const { context, mutate } = setup();
  act(() =>
    context.api.set(
      "listProviders",
      { query: { workspace_id: "ws_session" } },
      {
        items: [
          {
            id: "p1",
            definition: {
              name: "Local models",
              model_profiles: [
                {
                  name: "fast-model",
                  reasoning: true,
                  reasoning_effort_levels: [],
                },
              ],
            },
          },
        ],
      },
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  const effort = screen.getByRole("slider", { name: "Reasoning effort" });
  fireEvent.change(effort, { target: { value: "2" } });
  fireEvent.keyUp(effort, { key: "ArrowRight" });
  expect(
    screen.queryByRole("textbox", { name: "Reasoning effort" }),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Apply reasoning effort" }),
  ).toBeNull();
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({ body: { reasoning_effort: "medium" } }),
    ),
  );
});

it("can clear saved reasoning if the model no longer supports it", async () => {
  const { context, session, mutate } = setup();
  act(() =>
    context.api.set(
      "getSession",
      { path: { session_id: "s1" } },
      { ...session, model_ref: "p1/code-model", reasoning_effort: "high" },
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Session model" }));
  expect(screen.queryByRole("slider", { name: "Reasoning effort" })).toBeNull();
  expect(
    screen.getByText("Reasoning is not enabled for this model."),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Use model default" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "patchSession",
      expect.objectContaining({ body: { reasoning_effort: null } }),
    ),
  );
});

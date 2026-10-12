// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { Composer } from "../src/features/conversation/Composer";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RecordValue } from "../src/state/records";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function Draft({ id }: { id: string }) {
  const [session, setSession] = useState<RecordValue>({ workspace_id: null });
  return (
    <Composer
      session={session}
      run={{}}
      draftKey={id}
      onDraftChange={setSession}
      onRun={vi.fn()}
    />
  );
}
function context() {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const value = clientContext();
  value.api.set("getServiceSettings", {}, { version: 3, default_agent: null });
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getServiceSettings"
        ? { version: 3, default_agent: null }
        : { items: [] },
  }));
  return value;
}

it.each([
  [null, "DeepBuild"],
  ["ultrabuild", "UltraBuild"],
])(
  "uses %s as the configured draft default without a placeholder or implicit settings write",
  async (configured, label) => {
    const value = context();
    value.api.set(
      "getServiceSettings",
      {},
      { version: 3, default_agent: configured },
    );
    const mutate = vi.spyOn(value.api, "mutate");
    render(
      <PreferencesProvider>
        <ClientTestContext value={value}>
          <Draft id={`default-mode-${label}`} />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
      target: { value: "Build a game" },
    });
    expect(
      (
        screen.getByRole("button", {
          name: "Send message",
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(false);
    expect(
      screen.getByRole("button", { name: "Agent mode" }).textContent,
    ).toContain(label);
    fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
    expect(screen.queryByRole("option", { name: "Choose mode" })).toBeNull();
    expect(
      screen.queryByText("Choose a mode once. Your choice will be remembered."),
    ).toBeNull();
    fireEvent.click(
      screen.getByRole("option", {
        name: label === "DeepBuild" ? "UltraBuild" : "DeepBuild",
      }),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Agent mode" }).textContent,
      ).toContain(label === "DeepBuild" ? "UltraBuild" : "DeepBuild"),
    );
    expect(mutate).not.toHaveBeenCalled();
  },
);

it("changes the selected session mode directly after a task completes", async () => {
  const value = context();
  const mutate = vi.spyOn(value.api, "mutate").mockResolvedValue({
    status: 200,
    headers: {},
    data: { id: "s1", version: 5, mode: "deepbuild" },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={value}>
        <Composer
          session={{ id: "s1", version: 4, mode: "ultrabuild" }}
          run={{ id: "r1", status: "succeeded", mode: "ultrabuild" }}
          onRun={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  expect(
    screen.queryByRole("combobox", { name: "Default for new tasks" }),
  ).toBeNull();
  expect(
    document.querySelector(
      '[data-menu-trigger="agent-picker"] .menu-select-footer',
    ),
  ).toBeNull();
  fireEvent.click(screen.getByRole("option", { name: "DeepBuild" }));
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith("patchSession", {
      path: { session_id: "s1" },
      headers: { "If-Match": '"4"' },
      body: { mode: "deepbuild" },
    }),
  );
  expect(mutate).toHaveBeenCalledTimes(1);
  expect(
    value.api.snapshot(
      value.api.key("getSession", { path: { session_id: "s1" } }),
    ).data,
  ).toEqual({ id: "s1", version: 5, mode: "deepbuild" });
});

it("lets an independent follow-up start a new task or explicitly continue a selected task", async () => {
  const value = context();
  value.api.set(
    "listSessionDevelopments",
    { path: { session_id: "s1" } },
    {
      items: [
        { id: "task-game", goal: "Game collision", status: "completed" },
        { id: "task-touch", goal: "Touch input", status: "completed" },
      ],
    },
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { run_id: "next-run" },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={value}>
        <Composer
          session={{ id: "s1", mode: "deepbuild" }}
          run={{}}
          onRun={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Task relationship" }));
  fireEvent.click(
    screen.getByRole("option", { name: /Continue task: Game collision/ }),
  );
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Repair collision without removing touch input" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "createTurn",
      expect.objectContaining({
        body: expect.objectContaining({
          development_action: "continue",
          development_id: "task-game",
        }),
      }),
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Task relationship" }));
  fireEvent.click(screen.getByRole("option", { name: "New independent task" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Build a scoreboard" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "createTurn",
      expect.objectContaining({
        body: expect.objectContaining({ development_action: "new" }),
      }),
    ),
  );
  const requests = bridge.request.mock.calls.filter(
    ([operation]) => operation === "createTurn",
  );
  expect(requests[1][1].body.development_id).toBeUndefined();
});

it("offers explicit abandonment for a selected unfinished task without abandoning it on selection", async () => {
  const value = context();
  value.api.set(
    "listSessionDevelopments",
    { path: { session_id: "s1" } },
    {
      items: [
        {
          id: "paused-task",
          goal: "Finish game",
          status: "paused",
          revision: 7,
        },
      ],
    },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={value}>
        <Composer
          session={{ id: "s1", mode: "deepbuild" }}
          run={{}}
          onRun={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Task relationship" }));
  fireEvent.click(
    screen.getByRole("option", { name: /Continue task: Finish game/ }),
  );
  expect(value.openAction).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Task relationship" }));
  fireEvent.click(
    screen.getByRole("button", { name: "Abandon selected task" }),
  );
  expect(value.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "abandonDevelopment",
      initial: {},
      options: {
        path: { development_id: "paused-task" },
        headers: { "If-Match": '"7"' },
      },
    }),
  );
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "abandonDevelopment",
    ),
  ).toBe(false);
});

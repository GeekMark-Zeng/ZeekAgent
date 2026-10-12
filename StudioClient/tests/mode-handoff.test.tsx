// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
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
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup() {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const onRun = vi.fn();
  const run = {
    id: "run1",
    version: 8,
    generation: 2,
    status: "running",
    mode: "ultrabuild",
    development_id: "task1",
  };
  const session = {
    id: "s1",
    version: 4,
    mode: "deepbuild",
    workspace_id: null,
    active_run_id: "run1",
  };
  context.api.set(
    "getServiceSettings",
    {},
    { id: "settings", version: 1, default_agent: "deepbuild" },
  );
  context.api.set("getSession", { path: { session_id: "s1" } }, session);
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { items: [] },
  });
  const mutate = vi.spyOn(context.api, "mutate").mockResolvedValue({
    status: 202,
    headers: {},
    data: {
      id: "switch1",
      status: "preparing",
      target_mode: "deepbuild",
      source_run_id: "run1",
    },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Composer session={session} run={run} onRun={onRun} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, mutate, onRun };
}

it("switches the current frozen mode through a versioned handoff without a separate settings request", async () => {
  const { mutate } = setup();
  expect(
    screen.getByRole("button", { name: "Agent mode" }).textContent,
  ).toContain("UltraBuild");
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  fireEvent.click(
    within(screen.getByRole("listbox", { name: "Agent mode" })).getByRole(
      "option",
      { name: /DeepBuild/ },
    ),
  );
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "switchRunMode",
      expect.objectContaining({
        path: { run_id: "run1" },
        headers: { "If-Match": '"8"' },
        body: {
          expected_version: 8,
          expected_generation: 2,
          target_mode: "deepbuild",
        },
      }),
    ),
  );
  expect(
    mutate.mock.calls.some(([operation]) => operation === "patchSession"),
  ).toBe(false);
  expect(screen.getByText("Preparing mode switch")).toBeTruthy();
});

it("shows command waiting and recovery without claiming that the mode changed", async () => {
  const { context, onRun } = setup();
  act(() =>
    context.api.set(
      "getRunModeSwitch",
      { path: { run_id: "run1" } },
      {
        id: "switch1",
        status: "waiting_processes",
        target_mode: "deepbuild",
        pending_process_ids: ["process1"],
      },
    ),
  );
  expect(screen.getByText("Waiting for running commands")).toBeTruthy();
  expect(onRun).not.toHaveBeenCalled();
  act(() =>
    context.api.set(
      "getRunModeSwitch",
      { path: { run_id: "run1" } },
      {
        id: "switch1",
        status: "recovery_required",
        target_mode: "deepbuild",
        reason: "Inspect the command result first.",
      },
    ),
  );
  expect(screen.getByText("Recovery required before switching")).toBeTruthy();
  expect(screen.getByText("Inspect the command result first.")).toBeTruthy();
  expect(onRun).not.toHaveBeenCalled();
});

it("adopts the confirmed target execution only after the handoff completes", async () => {
  const { context, onRun } = setup();
  act(() =>
    context.api.set(
      "getRunModeSwitch",
      { path: { run_id: "run1" } },
      {
        id: "switch1",
        status: "completed",
        target_mode: "deepbuild",
        target_run_id: "run2",
      },
    ),
  );
  await waitFor(() => expect(onRun).toHaveBeenCalledWith("run2"));
  expect(screen.getByText("Mode switched")).toBeTruthy();
});

it("asks for an explicit versioned stop action while a command blocks the handoff", async () => {
  const { context } = setup();
  act(() =>
    context.api.set(
      "getRunModeSwitch",
      { path: { run_id: "run1" } },
      {
        id: "switch1",
        status: "waiting_processes",
        target_mode: "deepbuild",
        pending_process_ids: ["process1"],
      },
    ),
  );
  vi.spyOn(context.api, "read").mockResolvedValue({
    id: "process1",
    version: 6,
    generation: 2,
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Review stopping command" }),
  );
  await waitFor(() =>
    expect(context.openAction).toHaveBeenCalledWith({
      operation: "stopProcess",
      options: {
        path: { process_id: "process1" },
        headers: { "If-Match": '"6"' },
      },
      initial: { expected_version: 6, expected_generation: 2 },
    }),
  );
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "stopProcess",
    ),
  ).toBe(false);
});

it("offers only the current mode selection without a separate future-task selector", () => {
  const { mutate } = setup();
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  expect(
    screen.queryByRole("combobox", { name: "Default for new tasks" }),
  ).toBeNull();
  expect(screen.queryByText("Mode for the next task")).toBeNull();
  expect(mutate).not.toHaveBeenCalled();
});

it("renders distinct visible graphics for both build modes", () => {
  setup();
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  const menu = within(screen.getByRole("listbox", { name: "Agent mode" }));
  const ultra = menu
    .getByRole("option", { name: "UltraBuild" })
    .querySelector(".menu-glyph svg");
  const deep = menu
    .getByRole("option", { name: "DeepBuild" })
    .querySelector(".menu-glyph svg");
  expect(ultra).not.toBeNull();
  expect(deep).not.toBeNull();
  expect(ultra?.innerHTML).not.toEqual(deep?.innerHTML);
});

it("keeps the source mode after an uncertain request and reuses its request identity", async () => {
  const { mutate, context, onRun } = setup();
  mutate.mockRejectedValueOnce(new Error("Response not confirmed"));
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  fireEvent.click(
    within(screen.getByRole("listbox", { name: "Agent mode" })).getByRole(
      "option",
      { name: /DeepBuild/ },
    ),
  );
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith("Response not confirmed"),
  );
  expect(
    screen.getByRole("button", { name: "Agent mode" }).textContent,
  ).toContain("UltraBuild");
  expect(onRun).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  fireEvent.click(
    within(screen.getByRole("listbox", { name: "Agent mode" })).getByRole(
      "option",
      { name: /DeepBuild/ },
    ),
  );
  await waitFor(() => expect(mutate).toHaveBeenCalledTimes(2));
  expect(mutate.mock.calls[1]).toEqual(mutate.mock.calls[0]);
});

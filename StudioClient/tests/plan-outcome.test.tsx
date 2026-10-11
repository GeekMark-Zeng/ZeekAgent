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
import { PlanOutcome } from "../src/features/conversation/PlanOutcome";
import { ClientTestContext, clientContext } from "./client-test-context";
import { PreferencesProvider } from "../src/preferences";
import type { RecordValue } from "../src/state/records";

const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  downloadFile: vi.fn(),
  openExternal: vi.fn(),
}));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup(
  overrides: RecordValue = {},
  receipts: RecordValue[] = [],
  secondPage?: RecordValue[],
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ selectedSessionId: crypto.randomUUID() });
  const run = {
    id: crypto.randomUUID(),
    status: "succeeded",
    generation: 2,
    phases: [
      {
        phase: "intent",
        generation: 2,
        status: "completed",
        intent: { intent: "plan" },
      },
      { phase: "plan", generation: 2, status: "completed" },
    ],
    ...overrides,
  };
  context.api.set(
    "getServiceSettings",
    {},
    { version: 1, default_agent: "ultrabuild" },
  );
  const session = { id: context.selectedSessionId, mode: "plan", version: 3 };
  const latest: RecordValue = { ...session, version: 7, active_run_id: null };
  bridge.request.mockImplementation(async (operation, options) => {
    let data: unknown = {};
    if (operation === "getServiceSettings")
      data = { version: 1, default_agent: "ultrabuild" };
    if (operation === "listRunOperations")
      data = {
        items: options?.query?.cursor ? secondPage : receipts,
        next_cursor: !options?.query?.cursor && secondPage ? "page-2" : null,
      };
    if (operation === "getRun") data = run;
    if (operation === "getSession") data = latest;
    if (operation === "patchSession")
      data = { ...latest, ...(options?.body as object), version: 8 };
    if (operation === "createTurn") data = { run_id: "build-run" };
    if (operation === "getArtifact") data = { byte_length: 20 };
    if (operation === "getArtifactContent")
      return {
        status: 200,
        headers: {},
        data: null,
        body_base64: btoa("# Saved plan\n\nImplement it."),
      };
    return { status: 200, headers: {}, data };
  });
  const onRun = vi.fn();
  const tree = (connected = true) => (
    <PreferencesProvider>
      <ClientTestContext value={{ ...context, connected }}>
        <PlanOutcome session={session} run={run} onRun={onRun} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(tree());
  return {
    context,
    run,
    latest,
    onRun,
    reconnect: (connected: boolean) => view.rerender(tree(connected)),
  };
}
it.each(["completed", "skipped"])(
  "starts an UltraBuild turn from a completed Plan with %s intent analysis",
  async (intentStatus) => {
    const { onRun } = setup({
      phases: [
        {
          phase: "intent",
          generation: 2,
          status: intentStatus,
          intent: { intent: "plan" },
        },
        { phase: "plan", generation: 2, status: "completed" },
      ],
    });
    fireEvent.click(screen.getByRole("button", { name: "Build this plan" }));
    await waitFor(() => expect(onRun).toHaveBeenCalledWith("build-run"));
    expect(
      bridge.request.mock.calls.some(
        ([operation]) => operation === "patchSession",
      ),
    ).toBe(false);
    expect(bridge.request).toHaveBeenCalledWith(
      "createTurn",
      expect.objectContaining({
        requestId: expect.any(String),
        body: expect.objectContaining({
          mode: "ultrabuild",
          busy_action: "reject",
        }),
      }),
    );
    expect(
      bridge.request.mock.calls.filter(
        ([operation]) => operation === "createTurn",
      ),
    ).toHaveLength(1);
  },
);

it("keeps an explicitly selected DeepBuild mode when executing a saved plan", async () => {
  const { latest, onRun } = setup();
  latest.mode = "deepbuild";
  fireEvent.click(screen.getByRole("button", { name: "Build this plan" }));
  await waitFor(() => expect(onRun).toHaveBeenCalledWith("build-run"));
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "patchSession",
    ),
  ).toBe(false);
  expect(bridge.request).toHaveBeenCalledWith(
    "createTurn",
    expect.objectContaining({
      body: expect.objectContaining({ mode: "deepbuild" }),
    }),
  );
});

it("requires an implementation choice when no implementation default was selected", async () => {
  const { context } = setup();
  act(() =>
    context.api.set(
      "getServiceSettings",
      {},
      { version: 2, default_agent: null },
    ),
  );
  expect(
    (
      screen.getByRole("button", {
        name: "Build this plan",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Build this plan" }));
  expect(
    bridge.request.mock.calls.some(([operation]) => operation === "createTurn"),
  ).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Implementation mode" }));
  fireEvent.click(screen.getByRole("option", { name: /DeepBuild/ }));
  expect(
    (
      screen.getByRole("button", {
        name: "Build this plan",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(false);
});
it("does not offer Build for skipped intent analysis without a Plan decision", () => {
  setup({
    phases: [
      { phase: "intent", generation: 2, status: "skipped" },
      { phase: "plan", generation: 2, status: "completed" },
    ],
  });
  expect(screen.queryByRole("button", { name: "Build this plan" })).toBeNull();
});
it("does not offer a mode switch for an internal Build planning stage", async () => {
  setup({
    status: "running",
    phases: [
      {
        phase: "intent",
        generation: 2,
        status: "completed",
        intent: { intent: "code_change", needs_plan: true },
      },
      { phase: "plan", generation: 2, status: "completed" },
    ],
  });
  expect(screen.queryByRole("button", { name: "Build this plan" })).toBeNull();
});
it("previews only a plan backed by a successful public file receipt", async () => {
  setup({}, [
    {
      status: "failed",
      result: {
        path: ".plan/fake.md",
        status: "succeeded",
        after_file_artifact_id: "fake",
      },
    },
    {
      status: "succeeded",
      result: {
        path: ".plan/task.md",
        status: "succeeded",
        after_file_artifact_id: "plan-artifact",
      },
    },
  ]);
  await waitFor(() => expect(screen.getByText(".plan/task.md")).toBeTruthy());
  expect(screen.queryByText(".plan/fake.md")).toBeNull();
  expect(
    screen.getByText(/Plan files were saved to the execution directory/),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "View plan" }));
  await waitFor(() =>
    expect(screen.getByRole("heading", { name: "Saved plan" })).toBeTruthy(),
  );
  expect(bridge.request).toHaveBeenCalledWith("getArtifactContent", {
    path: { artifact_id: "plan-artifact" },
  });
});
it("retries an uncertain Build acceptance with the same frozen request", async () => {
  const { onRun } = setup();
  const implementation = bridge.request.getMockImplementation()!;
  let attempts = 0;
  bridge.request.mockImplementation(async (...args) => {
    if (args[0] === "createTurn" && ++attempts === 1)
      throw new Error("Network interrupted");
    return implementation(...args);
  });
  fireEvent.click(screen.getByRole("button", { name: "Build this plan" }));
  await waitFor(() =>
    expect(
      screen
        .getByRole("button", { name: "Build this plan" })
        .hasAttribute("disabled"),
    ).toBe(false),
  );
  fireEvent.click(screen.getByRole("button", { name: "Build this plan" }));
  await waitFor(() => expect(onRun).toHaveBeenCalledWith("build-run"));
  const calls = bridge.request.mock.calls.filter(([op]) => op === "createTurn");
  expect(calls).toHaveLength(2);
  expect(calls[1][1]).toEqual(calls[0][1]);
});
it("does not start Build over a different active run discovered before submission", async () => {
  const { latest, context } = setup();
  latest.active_run_id = "another-run";
  fireEvent.click(screen.getByRole("button", { name: "Build this plan" }));
  await waitFor(() => expect(context.notice).toHaveBeenCalled());
  expect(
    bridge.request.mock.calls.some(
      ([op]) => op === "createTurn" || op === "patchSession",
    ),
  ).toBe(false);
});
it("does not revive a previous generation's completed plan", () => {
  setup({ generation: 3 });
  expect(screen.queryByRole("button", { name: "Build this plan" })).toBeNull();
});

it("chooses the newest plan receipt even when operation IDs sort it before an older write", async () => {
  const receipt = (artifact: string, updated_at: string) => ({
    status: "succeeded",
    updated_at,
    result: {
      path: ".plan/task.md",
      status: "succeeded",
      after_file_artifact_id: artifact,
    },
  });
  setup({}, [
    receipt("new", "2026-09-19T12:02:00Z"),
    receipt("old", "2026-09-19T12:01:00Z"),
  ]);
  fireEvent.click(await screen.findByRole("button", { name: "View plan" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("getArtifact", {
      path: { artifact_id: "new" },
    }),
  );
});
it("loads later operation pages before deciding which plans were saved", async () => {
  setup(
    {},
    [],
    [
      {
        status: "succeeded",
        result: {
          path: ".plan/later.md",
          status: "succeeded",
          after_file_artifact_id: "later",
        },
      },
    ],
  );
  expect(await screen.findByText(".plan/later.md")).toBeTruthy();
});
it("does not display a plan that a later successful operation removed", async () => {
  const { context } = setup({}, [
    {
      status: "succeeded",
      updated_at: "2026-09-19T12:01:00Z",
      result: {
        path: ".plan/deleted.md",
        status: "succeeded",
        after_file_artifact_id: "old",
      },
    },
    {
      status: "succeeded",
      updated_at: "2026-09-19T12:02:00Z",
      normalized_action: { tool: "delete_file" },
      result: {
        path: ".plan/deleted.md",
        status: "succeeded",
        after_file_artifact_id: null,
      },
    },
  ]);
  await waitFor(() =>
    expect(
      context.api.snapshot(
        context.api.key(
          "listRunOperations",
          bridge.request.mock.calls.find(
            ([op]) => op === "listRunOperations",
          )![1],
        ),
      ).loaded,
    ).toBe(true),
  );
  expect(screen.queryByText(".plan/deleted.md")).toBeNull();
});
it("retains acceptance identity when the connection changes before the Build response", async () => {
  const { reconnect, onRun } = setup();
  const original = bridge.request.getMockImplementation()!;
  let resolve: (value: unknown) => void = () => {};
  let first = true;
  bridge.request.mockImplementation(async (...args) => {
    if (args[0] === "createTurn" && first) {
      first = false;
      return new Promise((done) => {
        resolve = done;
      });
    }
    return original(...args);
  });
  fireEvent.click(screen.getByRole("button", { name: "Build this plan" }));
  await waitFor(() =>
    expect(bridge.request.mock.calls.some(([op]) => op === "createTurn")).toBe(
      true,
    ),
  );
  reconnect(false);
  await act(async () =>
    resolve({ status: 202, headers: {}, data: { run_id: "build-run" } }),
  );
  reconnect(true);
  expect(
    screen
      .getByRole("button", { name: "Build this plan" })
      .hasAttribute("disabled"),
  ).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Build this plan" }));
  await waitFor(() => expect(onRun).toHaveBeenCalledWith("build-run"));
  const calls = bridge.request.mock.calls.filter(([op]) => op === "createTurn");
  expect(calls[1][1]).toEqual(calls[0][1]);
});

// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useState } from "react";
import { Composer } from "../src/features/conversation/Composer";
import { PreferencesProvider } from "../src/preferences";
import { type RecordValue } from "../src/state/records";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);

beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: {} });
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup(status = "running") {
  const context = clientContext();
  const session = { id: crypto.randomUUID(), version: 1, mode: "build" };
  const run = { id: "run-1", status, version: 4, generation: 2 };
  function Harness({ current }: { current: RecordValue }) {
    const [settingsOpen, setSettingsOpen] = useState(false);
    return (
      <>
        <button onClick={() => setSettingsOpen(true)}>Session settings</button>
        <Composer
          session={session}
          run={current}
          onRun={vi.fn()}
          settingsOpen={settingsOpen}
          onSettingsClose={() => setSettingsOpen(false)}
        />
      </>
    );
  }
  const view = (current: RecordValue) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Harness current={current} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const rendered = render(view(run));
  return { ...rendered, context, run, view };
}

it("replaces Send with Stop during a run and restores Send when it finishes", () => {
  const { rerender, run, view } = setup();
  expect(screen.getByRole("button", { name: "Cancel run" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
  rerender(view({ ...run, status: "succeeded" }));
  expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
  expect(screen.getByRole("button", { name: "Send message" })).toBeTruthy();
});

it("submits cancellation once while awaiting its response and preserves the draft", async () => {
  setup();
  bridge.request.mockImplementation((operation) =>
    operation === "cancelRun"
      ? new Promise(() => {})
      : Promise.resolve({ status: 200, headers: {}, data: {} }),
  );
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Keep this draft" } });
  const stop = screen.getByRole("button", {
    name: "Cancel run",
  }) as HTMLButtonElement;
  fireEvent.click(stop);
  fireEvent.click(stop);
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "cancelRun",
    ),
  ).toHaveLength(1);
  expect(bridge.request).toHaveBeenCalledWith("cancelRun", {
    path: { run_id: "run-1" },
    headers: { "If-Match": '"4"' },
    body: { expected_version: 4, expected_generation: 2 },
  });
  expect(stop.disabled).toBe(true);
  expect((input as HTMLTextAreaElement).value).toBe("Keep this draft");
});

it("keeps Enter available for steering while Stop occupies the action button", async () => {
  setup();
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Use a smaller change" } });
  expect(
    screen.getByText("Press Enter to steer the running task"),
  ).toBeTruthy();
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "submitRunInput",
      expect.objectContaining({
        path: { run_id: "run-1" },
        body: expect.objectContaining({
          kind: "steer",
          expected_generation: 2,
          input: expect.objectContaining({
            content_blocks: [{ type: "text", text: "Use a smaller change" }],
          }),
        }),
      }),
    ),
  );
  expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
});

it("blocks Enter steering and repeated cancellation while the run is stopping", () => {
  setup("cancelling");
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Keep this for later" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "submitRunInput",
    ),
  ).toBe(false);
  expect(
    (screen.getByRole("button", { name: "Cancel run" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
});

it("keeps Enter available to queue a new turn while the current run is active", async () => {
  setup();
  fireEvent.click(screen.getByRole("button", { name: "Session settings" }));
  fireEvent.change(
    screen.getByRole("combobox", { name: "Message action while running" }),
    { target: { value: "queue" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  expect(screen.getByText("Press Enter to queue the next turn")).toBeTruthy();
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Then update the docs" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "createTurn",
      expect.objectContaining({
        body: expect.objectContaining({ busy_action: "queue", mode: "build" }),
      }),
    ),
  );
});

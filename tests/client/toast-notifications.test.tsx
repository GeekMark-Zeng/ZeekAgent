// @vitest-environment jsdom
import { useRef } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientProvider } from "../../apps/studio/src/state/ClientProvider";
import { useClient } from "../../apps/studio/src/state/client-context";

vi.mock("../../packages/desktop-bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  desktopAvailable: () => false,
}));

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
});

function Content() {
  const { notice } = useClient();
  const sequence = useRef(0);
  const notify = () => notice(`Notice ${++sequence.current}.`);
  return (
    <>
      <button onClick={notify}>Notify</button>
      <button onClick={() => Array.from({ length: 10 }, notify)}>Burst</button>
    </>
  );
}
function show() {
  return render(
    <PreferencesProvider>
      <ClientProvider>
        <Content />
      </ClientProvider>
    </PreferencesProvider>,
  );
}
function notify(count = 1) {
  for (let index = 0; index < count; index++)
    fireEvent.click(screen.getByRole("button", { name: "Notify" }));
}
function advance(milliseconds: number) {
  act(() => vi.advanceTimersByTime(milliseconds));
}
function messages() {
  return screen.queryAllByRole("status").map((item) => item.textContent);
}

it("stacks three notices in arrival order instead of replacing them", () => {
  show();
  notify(3);
  expect(messages()).toEqual(["Notice 1.", "Notice 2.", "Notice 3."]);
});

it("lets the oldest notice fade before admitting a fourth", () => {
  show();
  notify(4);
  expect(screen.queryByText("Notice 1.")).not.toBeNull();
  expect(screen.queryByText("Notice 2.")).not.toBeNull();
  expect(screen.queryByText("Notice 3.")).not.toBeNull();
  expect(screen.queryByText("Notice 4.")).toBeNull();
  advance(180);
  expect(screen.queryByText("Notice 1.")).toBeNull();
  expect(messages()).toEqual(["Notice 2.", "Notice 3.", "Notice 4."]);
});

it("fades a manually dismissed notice before removing its content", () => {
  show();
  notify();
  fireEvent.click(screen.getByRole("button", { name: "Dismiss notification" }));
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.queryByText("Notice 1.")).not.toBeNull();
  advance(180);
  expect(screen.queryByText("Notice 1.")).toBeNull();
});

it("expires each notice independently without resetting an older countdown", () => {
  show();
  notify();
  advance(4000);
  notify();
  advance(1000);
  expect(messages()).toEqual(["Notice 2."]);
  expect(screen.queryByText("Notice 1.")).not.toBeNull();
  advance(180);
  expect(screen.queryByText("Notice 1.")).toBeNull();
  advance(3820);
  expect(messages()).toEqual([]);
  expect(screen.queryByText("Notice 2.")).not.toBeNull();
  advance(180);
  expect(screen.queryByText("Notice 2.")).toBeNull();
});

it("gives a queued notice five seconds from when it becomes visible", () => {
  show();
  notify(4);
  advance(180);
  advance(4820);
  expect(messages()).toEqual(["Notice 4."]);
  advance(179);
  expect(messages()).toEqual(["Notice 4."]);
  advance(1);
  expect(messages()).toEqual([]);
  expect(screen.queryByText("Notice 4.")).not.toBeNull();
  advance(180);
  expect(screen.queryByText("Notice 4.")).toBeNull();
});

it("bounds a rapid burst and eventually displays only its latest three notices", () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "Burst" }));
  expect(screen.queryByText("Notice 10.")).toBeNull();
  advance(180);
  expect(messages()).toEqual(["Notice 8.", "Notice 9.", "Notice 10."]);
  expect(screen.queryByText("Notice 4.")).toBeNull();
});

it("cancels notification timers when the provider unmounts", () => {
  const view = show();
  const backgroundTimers = vi.getTimerCount();
  notify(4);
  expect(vi.getTimerCount()).toBeGreaterThan(backgroundTimers);
  view.unmount();
  expect(vi.getTimerCount()).toBe(backgroundTimers);
});

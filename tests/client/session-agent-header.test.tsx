// @vitest-environment jsdom
import { useState } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { SessionAgentHeader } from "../../apps/studio/src/features/conversation/SessionAgentHeader";
import type { RecordValue } from "../../packages/client-core/records";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

function mount(invocations: RecordValue[] = [], onSelect = vi.fn()) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  function Header() {
    const [selected, setSelected] = useState("");
    return (
      <SessionAgentHeader
        invocations={invocations}
        selected={selected}
        onSelect={(id) => {
          onSelect(id);
          setSelected(id);
        }}
      />
    );
  }
  return {
    ...render(
      <PreferencesProvider>
        <Header />
      </PreferencesProvider>,
    ),
    onSelect,
  };
}

it("always offers the main agent before any invocation exists", () => {
  mount();
  expect(screen.getByRole("heading", { name: "Main session" })).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Back to main session" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Agent list" }));
  expect(screen.getAllByRole("option")).toHaveLength(1);
  expect(
    screen
      .getByRole("option", { name: "Main Agent" })
      .getAttribute("aria-selected"),
  ).toBe("true");
});

it("keeps every child available without changing the list trigger to its selected name", () => {
  const children = Array.from({ length: 9 }, (_, index) => ({
    id: `child-${index}`,
    kind: "subagent",
    title: `Worker ${index}`,
    status: "succeeded",
  }));
  const { onSelect } = mount(children);
  fireEvent.click(screen.getByRole("button", { name: "Agent list" }));
  expect(screen.getAllByRole("option")).toHaveLength(10);
  fireEvent.click(screen.getByRole("option", { name: "Worker 8" }));
  expect(onSelect.mock.calls).toEqual([["child-8"]]);
  expect(screen.getByRole("heading", { name: "Worker 8" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Agent list" }).textContent).toBe(
    "Agent list",
  );
  fireEvent.click(screen.getByRole("button", { name: "Back to main session" }));
  expect(onSelect.mock.calls).toEqual([["child-8"], [""]]);
  expect(screen.getByRole("heading", { name: "Main session" })).toBeTruthy();
});

it("supports keyboard selection and dismisses the menu back to its trigger", () => {
  const { onSelect } = mount([
    { id: "child", kind: "subagent", title: "Worker", status: "running" },
  ]);
  const trigger = screen.getByRole("button", { name: "Agent list" });
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  const list = screen.getByRole("listbox", { name: "Agent list" });
  fireEvent.keyDown(list, { key: "End" });
  expect(document.activeElement).toBe(
    screen.getByRole("option", { name: "Worker" }),
  );
  fireEvent.keyDown(document.activeElement!, { key: "Enter" });
  expect(onSelect.mock.calls).toEqual([["child"]]);
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  fireEvent.keyDown(screen.getByRole("listbox", { name: "Agent list" }), {
    key: "Escape",
  });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});

it("spins running agent indicators and stops when the run pauses", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const invocations = [
    { id: "main", kind: "main_agent", run_id: "run", status: "running" },
    {
      id: "child",
      kind: "subagent",
      run_id: "run",
      title: "Worker",
      status: "running",
    },
  ];
  const view = (status: string) => (
    <PreferencesProvider>
      <SessionAgentHeader
        invocations={invocations}
        run={{ id: "run", status }}
        onSelect={vi.fn()}
      />
    </PreferencesProvider>
  );
  const { rerender } = render(view("running"));
  fireEvent.click(screen.getByRole("button", { name: "Agent list" }));
  const running = screen.getAllByText("Running");
  expect(running).toHaveLength(2);
  for (const label of running)
    expect(label.classList.contains("activity-loading")).toBe(false);
  expect(screen.getAllByRole("progressbar", { name: "Running" })).toHaveLength(
    2,
  );
  rerender(view("paused"));
  expect(screen.queryByRole("progressbar")).toBeNull();
  const paused = screen.getAllByText("Run paused");
  expect(paused).toHaveLength(2);
  for (const label of paused)
    expect(label.classList.contains("activity-loading")).toBe(false);
});

it("uses the resumed run for main status without reviving cancelled children", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const invocations = [
    {
      id: "main",
      kind: "main_agent",
      run_id: "run",
      generation: 1,
      status: "cancelled",
    },
    {
      id: "child",
      kind: "subagent",
      run_id: "run",
      parent_id: "main",
      title: "Worker",
      status: "cancelled",
    },
  ];
  const view = (status: string, generation: number) => (
    <PreferencesProvider>
      <SessionAgentHeader
        invocations={invocations}
        run={{ id: "run", status, generation }}
        onSelect={vi.fn()}
      />
    </PreferencesProvider>
  );
  const { rerender } = render(view("cancelled", 1));
  fireEvent.click(screen.getByRole("button", { name: "Agent list" }));
  expect(screen.getAllByText("Cancelled")).toHaveLength(2);
  rerender(view("running", 2));
  expect(screen.getByText("Running")).toBeTruthy();
  expect(screen.getByText("Cancelled")).toBeTruthy();
  expect(screen.getAllByRole("progressbar", { name: "Running" })).toHaveLength(
    1,
  );
});

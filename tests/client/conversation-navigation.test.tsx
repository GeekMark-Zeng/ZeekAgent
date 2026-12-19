// @vitest-environment jsdom
import { selectSessionAgent } from "./session-agent-helpers";
import { CoordinationViewport } from "../../apps/studio/src/features/hyperagent/CoordinationTranscript";
import type { ReactNode } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ConversationPage } from "../../apps/studio/src/features/conversation/ConversationPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const stream = vi.hoisted(() => ({ revision: 0 }));
const messages = [
  {
    id: "u1",
    role: "user",
    content_blocks: [{ type: "text", text: "Build a tank game" }],
  },
  {
    id: "a1",
    role: "assistant",
    invocation_id: "main",
    content_blocks: [{ type: "text", text: "First implementation" }],
  },
  {
    id: "u2",
    role: "user",
    content_blocks: [{ type: "text", text: "Add keyboard controls" }],
  },
  {
    id: "a2",
    role: "assistant",
    invocation_id: "main",
    content_blocks: [{ type: "text", text: "Keyboard implementation" }],
  },
  {
    id: "u3",
    role: "user",
    content_blocks: [{ type: "text", text: "Check the result" }],
  },
  {
    id: "a3",
    role: "assistant",
    invocation_id: "main",
    content_blocks: [{ type: "text", text: "Final result" }],
  },
  {
    id: "child-input",
    role: "user",
    invocation_id: "child",
    content_blocks: [{ type: "text", text: "Private child task" }],
  },
  {
    id: "child-output",
    role: "assistant",
    invocation_id: "child",
    content_blocks: [{ type: "text", text: "Tester output" }],
  },
];
vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({
    panels,
    sessionHeader,
  }: {
    panels: { conversation: ReactNode; context: ReactNode };
    sessionHeader: ReactNode;
  }) => (
    <>
      <header>{sessionHeader}</header>
      {panels.conversation}
      {panels.context}
    </>
  ),
}));
vi.mock("../../apps/studio/src/features/conversation/Composer", () => ({
  Composer: () => <div aria-label="Composer">Composer</div>,
}));
vi.mock("../../apps/studio/src/state/use-run-stream", () => ({
  useRunStream: () => ({
    loaded: true,
    revision: stream.revision,
    run: { id: "r1", status: "succeeded" },
    messages,
    invocations: [
      {
        id: "main",
        kind: "main_agent",
        status: "succeeded",
        agent_ref: "builtin:build",
      },
      {
        id: "child",
        kind: "subagent",
        parent_id: "main",
        status: "succeeded",
        agent_ref: "builtin:tester",
      },
    ],
    approvals: [],
    questions: [],
    inputs: [],
    events: [],
    activeTools: [],
  }),
}));

const observers = new Set<ResizeObserverCallback>();
const originalScrollTo = HTMLElement.prototype.scrollTo;
let mainHeight = 3000;
let viewportHeight = 400;
let positions = new WeakMap<HTMLElement, number>();
const offsets: Record<string, number> = {
  u1: 20,
  a1: 100,
  u2: 1200,
  a2: 1300,
  u3: 2300,
  a3: 2400,
  "child-input": 20,
  "child-output": 120,
};
beforeEach(() => {
  mainHeight = 3000;
  viewportHeight = 400;
  positions = new WeakMap();
  stream.revision = 0;
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private callback: ResizeObserverCallback) {
        observers.add(callback);
      }
      observe() {}
      disconnect() {
        observers.delete(this.callback);
      }
    },
  );
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockImplementation(
    function (this: HTMLElement) {
      return this.classList.contains("message-scroll")
        ? viewportHeight
        : this.classList.contains("message-navigation-marks")
          ? 28
          : 0;
    },
  );
  vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockImplementation(
    function (this: HTMLElement) {
      return this.classList.contains("message-scroll")
        ? this.querySelector('[data-message-id="child-output"]')
          ? 800
          : mainHeight
        : this.classList.contains("message-navigation-marks")
          ? this.querySelectorAll("button").length * 14
          : 0;
    },
  );
  vi.spyOn(HTMLElement.prototype, "scrollTop", "get").mockImplementation(
    function (this: HTMLElement) {
      return Math.min(
        positions.get(this) || 0,
        Math.max(0, this.scrollHeight - this.clientHeight),
      );
    },
  );
  vi.spyOn(HTMLElement.prototype, "scrollTop", "set").mockImplementation(
    function (this: HTMLElement, value) {
      positions.set(
        this,
        Math.min(value, Math.max(0, this.scrollHeight - this.clientHeight)),
      );
    },
  );
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      if (this.classList.contains("message-navigation-marks"))
        return new DOMRect(0, 0, 24, 28);
      if (this.parentElement?.classList.contains("message-navigation-marks")) {
        const index = [...this.parentElement.children].indexOf(this);
        return new DOMRect(
          0,
          index * 14 - this.parentElement.scrollTop,
          24,
          14,
        );
      }
      if (this.classList.contains("message-scroll"))
        return new DOMRect(0, 0, 600, viewportHeight);
      if (this.dataset.messageId) {
        const area = this.closest<HTMLElement>(".message-scroll")!;
        const top =
          (offsets[this.dataset.messageId] || 0) +
          (area.querySelector('[role="tablist"]') ? 40 : 0) -
          area.scrollTop;
        return new DOMRect(
          40,
          top,
          500,
          this.classList.contains("user") ? 60 : 950,
        );
      }
      return new DOMRect(0, 0, 600, 32);
    },
  );
  HTMLElement.prototype.scrollTo = vi.fn(function (
    this: HTMLElement,
    options?: ScrollToOptions | number,
    y?: number,
  ) {
    if (typeof options === "number") this.scrollTop = y || 0;
    else if (options?.behavior !== "smooth") this.scrollTop = options?.top || 0;
  });
});
afterEach(() => {
  cleanup();
  observers.clear();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  HTMLElement.prototype.scrollTo = originalScrollTo;
});

function setup() {
  const context = clientContext({ connected: false });
  context.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { id: "s1", active_run_id: "r1" },
  );
  for (const id of ["main", "child"])
    context.api.set(
      "getInvocationContext",
      { path: { invocation_id: id } },
      { invocation_id: id, model_ref: `${id}-context-model` },
    );
  context.api.set(
    "getSessionContextWindow",
    { path: { session_id: "s1" } },
    { status: "ready", model_ref: "session-context-model" },
  );
  const ui = () => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationPage />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(ui());
  return {
    ...view,
    area: view.container.querySelector<HTMLElement>(".message-scroll")!,
    refresh: () => view.rerender(ui()),
  };
}
function openChild() {
  selectSessionAgent("tester");
}
function resize() {
  act(() =>
    observers.forEach((callback) => callback([], {} as ResizeObserver)),
  );
}

it("keeps the opened dispatch source visible as the rest of its long plan loads", () => {
  const rows = [{ id: "u1", text: "Inspect the export contract." }];
  mainHeight = 200;
  const { container } = render(<PreferencesProvider>
    <CoordinationViewport rows={rows} data={rows} sent={0} pending={false} sourceId="u1">
      <article className="message user" data-message-id="u1" tabIndex={-1}>{rows[0].text}</article>
    </CoordinationViewport>
  </PreferencesProvider>);
  const original = screen.getByText(rows[0].text);
  expect(document.activeElement).toBe(original);
  mainHeight = 3000;
  resize();
  expect(original.getBoundingClientRect().top).toBeGreaterThanOrEqual(0);
  expect(original.getBoundingClientRect().bottom).toBeLessThanOrEqual(viewportHeight);
  const area = container.querySelector<HTMLElement>(".message-scroll")!;
  area.scrollTop = 600;
  fireEvent.scroll(area);
  mainHeight = 3500;
  resize();
  expect(area.scrollTop).toBe(600);
});

it("follows the visible conversation when opening, switching and closing a child tab", () => {
  setup();
  expect(screen.getByText("session-context-model")).toBeTruthy();
  openChild();
  expect(screen.getByText("Tester output")).toBeTruthy();
  expect(screen.getByText("session-context-model")).toBeTruthy();
  expect(screen.queryByText("child-context-model")).toBeNull();
  expect(screen.queryByRole("group", { name: "Context owner" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Back to main session" }));
  expect(screen.getByText("session-context-model")).toBeTruthy();
  selectSessionAgent("tester");
  expect(screen.getByText("session-context-model")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Back to main session" }));
  expect(screen.getByText("session-context-model")).toBeTruthy();
  expect(screen.queryByText("child-context-model")).toBeNull();
  expect(screen.queryByRole("tablist", { name: "Context owner" })).toBeNull();
});

it("returns to the newest main output after closing a child panel even when the child was scrolled upward", () => {
  const { area, refresh } = setup();
  expect(area.scrollTop).toBe(2600);
  openChild();
  area.scrollTop = 50;
  fireEvent.scroll(area);
  mainHeight = 3400;
  stream.revision++;
  refresh();
  fireEvent.click(screen.getByRole("button", { name: "Back to main session" }));
  expect(area.scrollTop).toBe(3000);
  expect(screen.queryByRole("button", { name: "Jump to latest" })).toBeNull();
});

it("preserves independent reading positions when switching between main and child tabs", () => {
  const { area, container } = setup();
  area.scrollTop = 600;
  fireEvent.scroll(area);
  const original = container
    .querySelector<HTMLElement>('[data-message-id="a1"]')!
    .getBoundingClientRect().top;
  openChild();
  area.scrollTop = 60;
  fireEvent.scroll(area);
  fireEvent.click(screen.getByRole("button", { name: "Back to main session" }));
  expect(
    container
      .querySelector<HTMLElement>('[data-message-id="a1"]')!
      .getBoundingClientRect().top,
  ).toBe(original);
  selectSessionAgent("tester");
  expect(area.scrollTop).toBe(60);
});

it("offers an immediate jump whenever the reader leaves the bottom", () => {
  const { area } = setup();
  area.scrollTop = 2560;
  fireEvent.scroll(area);
  const jump = screen.getByRole("button", { name: "Jump to latest" });
  expect(jump.textContent).toBe("");
  fireEvent.click(jump);
  expect(area.scrollTop).toBe(2600);
  expect(screen.queryByRole("button", { name: "Jump to latest" })).toBeNull();
});

it("follows growing content and restored viewport size without interrupting a reader above the bottom", () => {
  const { area } = setup();
  mainHeight = 3400;
  resize();
  expect(area.scrollTop).toBe(3000);
  viewportHeight = 0;
  fireEvent.scroll(area);
  resize();
  viewportHeight = 500;
  resize();
  expect(area.scrollTop).toBe(2900);
  area.scrollTop = 600;
  fireEvent.scroll(area);
  mainHeight = 3800;
  resize();
  expect(area.scrollTop).toBe(600);
});

it("previews user messages and jumps to their exact positions without exposing child messages", () => {
  const { container } = setup();
  const nav = screen.getByRole("navigation", { name: "Message navigation" });
  expect(within(nav).getAllByRole("button")).toHaveLength(3);
  const second = within(nav).getByRole("button", { name: "Go to message 2" });
  fireEvent.pointerEnter(second);
  expect(screen.getByRole("tooltip").textContent).toContain(
    "Add keyboard controls",
  );
  expect(screen.getByRole("tooltip").textContent).not.toContain(
    "Keyboard implementation",
  );
  fireEvent.click(second);
  const target = container.querySelector<HTMLElement>(
    '[data-message-id="u2"]',
  )!;
  expect(target.getBoundingClientRect().top).toBeGreaterThanOrEqual(0);
  expect(target.getBoundingClientRect().top).toBeLessThanOrEqual(48);
  fireEvent.pointerLeave(second);
  expect(screen.queryByRole("tooltip")).toBeNull();
  openChild();
  expect(
    screen.queryByRole("navigation", { name: "Message navigation" }),
  ).toBeNull();
});

it("supports keyboard navigation to the last user message", () => {
  const { container } = setup();
  const first = screen.getByRole("button", { name: "Go to message 1" });
  fireEvent.keyDown(first, { key: "End" });
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "Go to message 3" }),
  );
  expect(
    container
      .querySelector<HTMLElement>('[data-message-id="u3"]')!
      .getBoundingClientRect().top,
  ).toBeLessThanOrEqual(48);
});

it("keeps the current message marker visible when the navigation rail cannot fit all messages", () => {
  setup();
  const current = screen.getByRole("button", { name: "Go to message 3" });
  const bounds = current.parentElement!.getBoundingClientRect();
  expect(current.getBoundingClientRect().top).toBeGreaterThanOrEqual(
    bounds.top,
  );
  expect(current.getBoundingClientRect().bottom).toBeLessThanOrEqual(
    bounds.bottom,
  );
});

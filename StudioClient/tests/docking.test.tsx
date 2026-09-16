// @vitest-environment jsdom
import { createRef, useState } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { DockviewApi } from "dockview-react";
import { DockLayout } from "../src/features/docking/DockLayout";
import {
  decodeLayout,
  layoutStorageKey,
  movePanel,
  panelIds,
  saveLayout,
} from "../src/features/docking/layout";
import { PreferencesProvider } from "../src/preferences";

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function Draft() {
  const [value, setValue] = useState("");
  return (
    <textarea
      aria-label="Draft"
      value={value}
      onChange={(event) => setValue(event.target.value)}
    />
  );
}
function mount() {
  const controller = createRef<DockviewApi>();
  const result = render(
    <PreferencesProvider>
      <DockLayout
        controller={controller}
        toolbar={<span>Tools</span>}
        panels={{
          conversation: <Draft />,
          changes: <p>Changes content</p>,
          context: <p>Context content</p>,
          run: <p>Run content</p>,
          output: <p>Output content</p>,
          processes: <p>Processes content</p>,
          checkpoints: <p>Checkpoints content</p>,
        }}
      />
    </PreferencesProvider>,
  );
  act(() => controller.current!.layout(1100, 750));
  return { ...result, api: controller.current! };
}

function mountOverflowMenu() {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      if (this.classList.contains("dv-tabs-container"))
        return new DOMRect(0, 0, 100, 38);
      if (this.classList.contains("dv-tab"))
        return new DOMRect(200, 0, 140, 38);
      return new DOMRect(0, 0, 1100, 750);
    },
  );
  const { api } = mount();
  const group = api.getPanel("output")!.group;
  fireEvent.scroll(group.element.querySelector(".dv-tabs-container")!);
  fireEvent.click(
    group.element.querySelector(".dv-tabs-overflow-dropdown-default")!,
  );
  const menu = document.querySelector<HTMLElement>(".dv-tabs-overflow-container")!;
  return { api, group, menu };
}

it("closes an overflow panel and dismisses the menu without activating it", () => {
  const { api, group, menu } = mountOverflowMenu();
  fireEvent.click(
    within(menu).getByRole("button", { name: "Close panel: Processes" }),
  );
  expect(api.getPanel("processes")).toBeUndefined();
  expect(group.activePanel?.id).toBe("output");
  expect(document.querySelector(".dv-tabs-overflow-container")).toBeNull();
});

it.each(["Enter", " "])("closes an overflow panel with the %j key", (key) => {
  const { api, group, menu } = mountOverflowMenu();
  const close = within(menu).getByRole("button", {
    name: "Close panel: Processes",
  });
  act(() => close.focus());
  fireEvent.keyDown(close, { key });
  expect(api.getPanel("processes")?.id).toBeUndefined();
  expect(group.activePanel?.id).toBe("output");
  expect(document.querySelector(".dv-tabs-overflow-container")).toBeNull();
});

it("moves panels across groups, resizes and floats them, then restores that layout", async () => {
  const { api, unmount } = mount();
  expect(api.groups).toHaveLength(3);
  expect(api.panels.map((panel) => panel.id).sort()).toEqual(
    [...panelIds].sort(),
  );
  act(() => {
    movePanel(api, "output", "left");
    api
      .getPanel("processes")!
      .api.moveTo({ group: api.getPanel("changes")!.group, index: 1 });
    api.getPanel("output")!.api.setSize({ width: 230 });
    movePanel(api, "context", "float");
  });
  expect(api.getPanel("output")!.group.id).not.toBe(
    api.getPanel("checkpoints")!.group.id,
  );
  expect(
    api.getPanel("changes")!.group.panels.map((panel) => panel.id),
  ).toEqual(["changes", "processes", "run"]);
  expect(api.getPanel("output")!.api.width).toBeCloseTo(230, -1);
  expect(api.getPanel("context")!.api.location.type).toBe("floating");
  await waitFor(() =>
    expect(
      decodeLayout(localStorage.getItem(layoutStorageKey))?.floatingGroups,
    ).toHaveLength(1),
  );
  const state = api.toJSON();
  unmount();
  const restored = mount().api;
  expect(restored.getPanel("context")!.api.location.type).toBe("floating");
  expect(
    restored.getPanel("changes")!.group.panels.map((panel) => panel.id),
  ).toEqual(["changes", "processes", "run"]);
  const structure = (value: unknown) =>
    JSON.parse(
      JSON.stringify(value, (key, item) => (key === "size" ? undefined : item)),
    );
  expect(structure(restored.toJSON().grid.root)).toEqual(
    structure(state.grid.root),
  );
  expect(restored.getPanel("output")!.api.width).toBeCloseTo(230, -1);
});

it("preserves an unsent draft during moves and reset, and reopens a closed tool from the layout menu", () => {
  const { api } = mount();
  const draft = screen.getByLabelText("Draft") as HTMLTextAreaElement;
  fireEvent.change(draft, { target: { value: "Keep this unsent message" } });
  act(() => {
    movePanel(api, "conversation", "bottom");
    movePanel(api, "output", "float");
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Close panel: Processes" }),
  );
  expect(api.getPanel("processes")).toBeUndefined();
  fireEvent.click(screen.getByRole("button", { name: "Panel layout" }));
  fireEvent.click(screen.getByRole("option", { name: "Processes" }));
  expect(api.getPanel("processes")!.api.isVisible).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Panel layout" }));
  fireEvent.click(
    screen.getByRole("option", { name: "Restore default layout" }),
  );
  expect(api.groups).toHaveLength(3);
  expect(api.toJSON().floatingGroups || []).toHaveLength(0);
  expect(screen.getByLabelText("Draft")).toBe(draft);
  expect(draft.value).toBe("Keep this unsent message");
  expect(
    screen.queryByRole("button", { name: "Close panel: Conversation" }),
  ).toBeNull();
});

it("offers keyboard-operable placement, grouping and floating actions for each active panel", () => {
  const { api } = mount();
  const menu = () => {
    const group = api.getPanel("output")!.group.element;
    fireEvent.click(
      group.querySelector<HTMLButtonElement>('[aria-label="Panel actions"]')!,
    );
  };
  menu();
  fireEvent.click(screen.getByRole("option", { name: "Dock top" }));
  expect(api.getPanel("output")!.group.id).not.toBe(
    api.getPanel("checkpoints")!.group.id,
  );
  menu();
  fireEvent.click(screen.getByRole("option", { name: "Float panel" }));
  expect(api.getPanel("output")!.api.location.type).toBe("floating");
  menu();
  fireEvent.click(
    screen.getByRole("option", { name: "Merge with: Conversation" }),
  );
  expect(api.getPanel("output")!.group.id).toBe(
    api.getPanel("conversation")!.group.id,
  );
});

it("recovers from broken saved layouts and refuses unknown panels and external windows", () => {
  expect(decodeLayout("{broken")).toBeNull();
  const first = mount();
  const saved = { version: 1, layout: first.api.toJSON() };
  first.unmount();
  expect(decodeLayout(JSON.stringify({ ...saved, version: 9 }))).toBeNull();
  expect(
    decodeLayout(
      JSON.stringify({
        ...saved,
        layout: { ...saved.layout, popoutGroups: [{}] },
      }),
    ),
  ).toBeNull();
  expect(
    decodeLayout(
      JSON.stringify({
        ...saved,
        layout: {
          ...saved.layout,
          panels: { ...saved.layout.panels, unknown: {} },
        },
      }),
    ),
  ).toBeNull();
  localStorage.setItem(
    layoutStorageKey,
    JSON.stringify({ ...saved, layout: { ...saved.layout, grid: {} } }),
  );
  const restored = mount().api;
  expect(restored.panels).toHaveLength(7);
  expect(restored.getPanel("conversation")!.api.isVisible).toBe(true);
  const write = vi
    .spyOn(Storage.prototype, "setItem")
    .mockImplementation(() => {
      throw new Error("Quota exceeded");
    });
  expect(saveLayout(restored)).toBe(false);
  write.mockRestore();
});

it("restores floating panels with usable dimensions on the first render", () => {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      return this.isConnected ? new DOMRect(0, 0, 1100, 750) : new DOMRect();
    },
  );
  const first = mount();
  act(() => movePanel(first.api, "context", "float"));
  saveLayout(first.api);
  first.unmount();
  expect(
    decodeLayout(localStorage.getItem(layoutStorageKey))!.floatingGroups![0]
      .position.width,
  ).toBeGreaterThanOrEqual(300);
  const restored = mount().api.toJSON().floatingGroups![0].position;
  expect(restored.width).toBeGreaterThanOrEqual(300);
  expect(restored.height).toBeGreaterThanOrEqual(300);
});

it("keeps split columns within the available width when the window becomes narrow", () => {
  const { api } = mount();
  act(() => {
    movePanel(api, "changes", "left");
    api.layout(564, 470);
  });
  const columns = ["changes", "conversation", "context"].map(
    (id) => api.getPanel(id)!.api.width,
  );
  expect(columns.reduce((sum, width) => sum + width, 0)).toBeLessThanOrEqual(
    564,
  );
});

it("moves a floating window by its title bar even when the first mouse movement is large", () => {
  vi.stubGlobal(
    "PointerEvent",
    class extends MouseEvent {
      pointerType = "mouse";
      pointerId = 1;
    },
  );
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      if (this.classList.contains("dv-resize-container"))
        return new DOMRect(
          parseFloat(this.style.left) || 0,
          parseFloat(this.style.top) || 0,
          parseFloat(this.style.width) || 300,
          parseFloat(this.style.height) || 300,
        );
      return new DOMRect(0, 0, 1100, 750);
    },
  );
  const { api } = mount();
  act(() => movePanel(api, "context", "float"));
  const floating = document.querySelector<HTMLElement>(".dv-resize-container")!;
  const before = floating.getBoundingClientRect();
  fireEvent.pointerDown(document.querySelector(".dv-floating-titlebar")!, {
    button: 0,
    clientX: before.x + 30,
    clientY: before.y + 10,
  });
  fireEvent.pointerMove(window, {
    buttons: 1,
    clientX: before.x + 45,
    clientY: before.y + 25,
  });
  fireEvent.pointerMove(window, {
    buttons: 1,
    clientX: before.x + 100,
    clientY: before.y + 80,
  });
  fireEvent.pointerUp(window, { button: 0 });
  expect(floating.getBoundingClientRect().x).toBeGreaterThan(before.x + 40);
  expect(floating.getBoundingClientRect().y).toBeGreaterThan(before.y + 40);
  expect(api.getPanel("context")!.api.location.type).toBe("floating");
});

// @vitest-environment jsdom
import { createRef, useState, type ComponentProps } from "react";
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
import { DockLayout } from "../../apps/studio/src/features/docking/DockLayout";
import {
  decodeLayout,
  addBrowserTab,
  layoutStorageKey,
  movePanel,
  panelIds,
  saveLayout,
} from "../../apps/studio/src/features/docking/layout";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { TooltipLayer } from "../../apps/studio/src/TooltipLayer";
import { readFileSync } from "node:fs";

const dockStyles = readFileSync(
  "node_modules/dockview-react/dist/styles/dockview.css",
  "utf8",
);

let style: HTMLStyleElement;

beforeEach(() => {
  style = document.createElement("style");
  style.textContent = dockStyles;
  document.head.append(style);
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
  delete window.zeekDesktop;
  style.remove();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it.each(["manual", "responsive"] as const)(
  "hides the inspector body as well as its tabs after %s collapse",
  async (collapse) => {
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
      function (this: HTMLElement) {
        return this.isConnected && !this.closest(".dv-hidden")
          ? new DOMRect(0, 0, 1100, 750)
          : new DOMRect();
      },
    );
    const { api } = mount();
    act(() => api.getPanel("context")!.api.setActive());
    const visibleContent = () =>
      screen.queryAllByRole("paragraph").map((element) => element.textContent);
    await waitFor(() => expect(visibleContent()).toEqual(["Context content"]));
    const context = screen.getByText("Context content");
    const toggle = screen.getByRole("button", { name: "Toggle inspector" });
    const expandedArtwork = toggle.querySelector("svg")!.innerHTML;
    if (collapse === "manual")
      fireEvent.click(screen.getByRole("button", { name: "Toggle inspector" }));
    else act(() => api.layout(760, 600));
    await act(async () => {
      await new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      );
    });
    expect(visibleContent()).toEqual([]);
    expect(screen.queryByRole("tab", { name: "Context" })).toBeNull();
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(toggle.querySelector("svg")!.innerHTML).not.toBe(expandedArtwork);
    fireEvent.click(screen.getByRole("button", { name: "Toggle inspector" }));
    await waitFor(() => expect(visibleContent()).toEqual(["Context content"]));
    expect(screen.getByText("Context content")).toBe(context);
    expect(toggle.querySelector("svg")!.innerHTML).toBe(expandedArtwork);
    fireEvent.pointerDown(context);
    expect(
      screen
        .getByRole("button", { name: "Toggle inspector" })
        .getAttribute("aria-expanded"),
    ).toBe("true");
  },
);

it("keeps the inspector visually hidden when an already compact window shrinks again", async () => {
  const { api } = mount();
  act(() => api.layout(760, 600));
  await waitFor(() =>
    expect(api.getPanel("changes")!.group.api.isVisible).toBe(false),
  );
  expect(screen.queryByRole("tab", { name: "Changes" })).toBeNull();
  act(() => api.layout(510, 560));
  await waitFor(() =>
    expect(api.getPanel("conversation")!.api.width).toBe(510),
  );
  expect(screen.queryByRole("tab", { name: "Changes" })).toBeNull();
});

it("restores a usable sidebar width after shrinking directly to the minimum window", async () => {
  const { api } = mount();
  act(() => api.layout(510, 560));
  await waitFor(() =>
    expect(api.getPanel("changes")!.group.api.isVisible).toBe(false),
  );
  act(() => api.layout(1100, 750));
  await waitFor(() =>
    expect(api.getPanel("changes")!.api.location.type).toBe("grid"),
  );
  expect(api.getPanel("changes")!.api.width).toBeGreaterThanOrEqual(280);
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
function mount(panelRequest?: ComponentProps<typeof DockLayout>["panelRequest"]) {
  const controller = createRef<DockviewApi>();
  const result = render(
    <PreferencesProvider>
      <DockLayout
        sessionId="session-a"
        panelRequest={panelRequest}
        controller={controller}
        toolbar={<span>Tools</span>}
        panels={{
          conversation: <Draft />,
          changes: <p>Changes content</p>,
          browser: <p>Browser content</p>,
          context: <p>Context content</p>,
          trace: <p>Trace content</p>,
          checkpoints: <p>Checkpoints content</p>,
        }}
      />
    </PreferencesProvider>,
  );
  act(() => controller.current!.layout(1100, 750));
  return { ...result, api: controller.current! };
}

it("offers both tab types at the end of the inspector and replaces the chooser in place", async () => {
  const { api } = mount();
  const group = api.getPanel("changes")!.group;
  const previous = group.panels.map((panel) => panel.id);
  for (const label of ["New browser tab", "File preview"]) {
    fireEvent.click(screen.getByRole("button", { name: "Add tab" }));
    const chooser = group.activePanel!;
    expect(screen.getByRole("tab", { name: "New tab" })).toBeTruthy();
    expect(screen.getByRole("tab", { name: "New browser tab" })).toBeTruthy();
    expect(group.panels.at(-1)?.id).toBe(chooser.id);
    fireEvent.click(await screen.findByRole("button", { name: label }));
    expect(group.panels.map((panel) => panel.id).slice(0, -1)).toEqual(
      previous,
    );
    expect(group.activePanel!.id).toMatch(
      label === "File preview" ? /^files:/ : /^browser:/,
    );
    const chosen = group.activePanel!;
    act(() =>
      chosen.api.updateParameters({
        privatePath: "/do-not-store/private.html",
      }),
    );
    saveLayout(api);
    const saved = localStorage.getItem(layoutStorageKey)!;
    expect(saved).not.toContain("do-not-store");
    expect(decodeLayout(saved)?.panels[chosen.id]?.id).toBe(chosen.id);
    act(() => group.activePanel!.api.close());
  }
});

it("shows the current browser tab title and URL in its tooltip", async () => {
  const { api } = mount();
  render(
    <PreferencesProvider>
      <TooltipLayer />
    </PreferencesProvider>,
  );
  act(() => {
    const page = api.getPanel("browser")!.api;
    page.setTitle("A page title longer than its tab");
    page.updateParameters({ browserUrl: "https://example.test/a/long/path" });
    page.setActive();
  });
  const tab = screen.getByRole("tab", {
    name: "A page title longer than its tab",
  });
  fireEvent.pointerOver(
    within(tab).getByText("A page title longer than its tab"),
  );
  await waitFor(
    () => {
      const tooltip = screen.getByRole("tooltip");
      expect(tooltip.querySelector("strong")?.textContent).toBe(
        "A page title longer than its tab",
      );
      expect(tooltip.querySelector("p")?.textContent).toBe(
        "https://example.test/a/long/path",
      );
    },
    { timeout: 2000 },
  );
});

it("restores multiple browser tabs without persisting browsing addresses or merging into the main session", () => {
  const first = mount();
  const id = "browser:00000000-0000-4000-8000-000000000001";
  act(() => {
    addBrowserTab(first.api, (value) => value, id);
    first.api
      .getPanel(id)!
      .api.setTitle("Private https://private.example/token");
    saveLayout(first.api);
  });
  expect(localStorage.getItem(layoutStorageKey)).not.toContain(
    "private.example",
  );
  first.unmount();
  const { api } = mount();
  expect(api.getPanel(id)).toBeTruthy();
  expect(api.getPanel(id)!.group).not.toBe(api.getPanel("conversation")!.group);
  act(() => api.layout(760, 600));
  act(() => api.layout(1100, 750));
  expect(api.getPanel(id)).toBeTruthy();
});

it("closes only the removed browser page and keeps other tabs during responsive restoration", async () => {
  const request = vi.fn().mockResolvedValue({ tabs: [] });
  window.zeekDesktop = {
    browsing: { request, onOpened: () => () => {} },
  } as never;
  const { api } = mount();
  const id = "browser:00000000-0000-4000-8000-000000000002";
  act(() => addBrowserTab(api, (value) => value, id));
  act(() => api.getPanel(id)!.api.close());
  await waitFor(() =>
    expect(request).toHaveBeenCalledWith({ action: "close", id }),
  );
  expect(
    request.mock.calls.filter(([value]) => value.action === "close"),
  ).toHaveLength(1);
  expect(api.getPanel("browser")).toBeTruthy();
  expect(api.getPanel("verification")).toBeUndefined();
});

it("keeps repeated new-tab requests within the browser resource boundary", () => {
  const { api } = mount();
  act(() => {
    for (let index = 0; index < 33; index++)
      addBrowserTab(api, (value) => value);
    saveLayout(api);
  });
  expect(
    api.panels.filter((panel) => panel.id.startsWith("browser")),
  ).toHaveLength(32);
  expect(decodeLayout(localStorage.getItem(layoutStorageKey))).toBeTruthy();
});

it("places a newly active browser tab at the leading edge instead of behind overflowing tool tabs", () => {
  const { api } = mount();
  const id = "browser:00000000-0000-4000-8000-000000000003";
  act(() => addBrowserTab(api, (value) => value, id));
  expect(api.getPanel(id)!.group.panels[0].id).toBe(id);
  expect(api.getPanel(id)!.group.activePanel?.id).toBe(id);
});

it("opens owned verification pages as browser tabs without stealing selection on each step", async () => {
  let changed: (state: unknown) => void = () => {};
  const execution = {
    id: "a".repeat(48),
    session_id: "session-a",
    run_id: "run-a",
    step: "browser_click",
    control: "automatic",
    viewport: { width: 1280, height: 720 },
    entry_path: "game/index.html",
    url: "https://snapshot.test/index.html",
    title: "Game",
  };
  const value = { available: true, error: "", executions: [execution] };
  const inspect = vi.fn();
  window.zeekDesktop = {
    browser: {
      state: async () => value,
      onChanged: (callback: typeof changed) => {
        changed = callback;
        return () => {};
      },
      inspect,
    },
  } as never;
  const { api } = mount();
  const id = `agent-browser:${execution.id}`;
  await waitFor(() => expect(api.getPanel(id)).toBeTruthy());
  expect(api.getPanel(id)!.api.isVisible).toBe(true);
  expect(api.getPanel("verification")).toBeUndefined();
  act(() => api.getPanel("changes")!.api.setActive());
  act(() =>
    changed({
      ...value,
      executions: [{ ...execution, step: "browser_screenshot" }],
    }),
  );
  expect(api.getPanel("changes")!.api.isVisible).toBe(true);
  act(() => api.getPanel(id)!.api.close());
  act(() => changed(value));
  expect(api.getPanel(id)).toBeUndefined();
  expect(inspect).not.toHaveBeenCalled();
});

it("shows captured screenshots separately and returns to the live page on the next browser action", async () => {
  let emit: (state: unknown) => void = () => {};
  const execution = {
    id: "a".repeat(48),
    session_id: "session-a",
    run_id: "run-a",
    step: "browser_click",
    control: "automatic",
    viewport: { width: 800, height: 600 },
  };
  const initial = { available: true, error: "", executions: [execution] };
  window.zeekDesktop = {
    browser: {
      state: async () => initial,
      onChanged: (callback: typeof emit) => {
        emit = callback;
        return () => {};
      },
    },
  } as never;
  const { api } = mount();
  const live = `agent-browser:${execution.id}`;
  await waitFor(() => expect(api.activePanel?.id).toBe(live));
  const capture = {
    ...initial,
    executions: [{ ...execution, step: "browser_screenshot" }],
    screenshots: [
      {
        session_id: "session-a",
        execution_id: execution.id,
        run_id: "run-a",
        artifact_id: "shot",
      },
    ],
  };
  act(() => emit(capture));
  expect(api.activePanel?.id).toBe("verification");
  act(() => emit({ ...capture, executions: [execution] }));
  expect(api.activePanel?.id).toBe(live);
  act(() =>
    emit({
      ...capture,
      executions: [],
      screenshots: [
        ...capture.screenshots,
        { ...capture.screenshots[0], artifact_id: "final-shot" },
      ],
    }),
  );
  expect(api.activePanel?.id).toBe("verification");
  expect(api.getPanel(live)).toBeUndefined();
});

it.each([false, true])(
  "reveals the selected tab with outer clipping=%s and preserves deliberate scrolling",
  async (clipped) => {
    const resized = new Map<ResizeObserverCallback, Set<Element>>();
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(callback: ResizeObserverCallback) {
          resized.set(callback, this.targets);
        }
        targets = new Set<Element>();
        observe(target: Element) {
          this.targets.add(target);
        }
        unobserve(target: Element) {
          this.targets.delete(target);
        }
        disconnect() {
          this.targets.clear();
        }
      },
    );
    const { api } = mount();
    const strip = api
      .getPanel("trace")!
      .group.element.querySelector<HTMLElement>(".dv-tabs-container")!;
    vi.spyOn(strip, "getBoundingClientRect").mockImplementation(
      () => new DOMRect(0, 0, 200, 38),
    );
    if (clipped)
      vi.spyOn(
        strip.parentElement!,
        "getBoundingClientRect",
      ).mockImplementation(() => new DOMRect(0, 0, 180, 38));
    const tab = strip
      .querySelector<HTMLElement>('[data-dock-tab="trace"]')!
      .closest<HTMLElement>(".dv-tab")!;
    vi.spyOn(tab, "getBoundingClientRect").mockImplementation(
      () => new DOMRect(300 - strip.scrollLeft, 0, 160, 34),
    );
    act(() => api.getPanel("trace")!.api.setActive());
    await waitFor(() =>
      expect(strip.scrollLeft).toBeGreaterThanOrEqual(clipped ? 280 : 260),
    );
    fireEvent.wheel(strip, { deltaX: -80 });
    strip.scrollLeft = 40;
    act(() =>
      resized.forEach((targets, callback) => {
        if (targets.has(strip))
          callback(
            [
              {
                target: strip,
                contentRect: strip.getBoundingClientRect(),
                borderBoxSize: [{ inlineSize: 200, blockSize: 38 }],
                contentBoxSize: [{ inlineSize: 200, blockSize: 38 }],
                devicePixelContentBoxSize: [],
              },
            ],
            {} as ResizeObserver,
          );
      }),
    );
    await act(async () => {
      await new Promise((resolve) => requestAnimationFrame(resolve));
    });
    expect(strip.scrollLeft).toBe(40);
  },
);

it("omits verification pages from saved layouts without losing user tabs or other panels", () => {
  const { api } = mount();
  const id = `agent-browser:${"b".repeat(48)}` as const;
  act(() => {
    api.addPanel({
      id,
      component: "studio",
      title: "Private page",
      params: { browserUrl: "https://secret.test/" },
      position: { referencePanel: "browser", direction: "within" },
    });
    saveLayout(api);
  });
  const saved = localStorage.getItem(layoutStorageKey)!;
  expect(saved).not.toContain(id);
  expect(saved).not.toContain("secret.test");
  const decoded = decodeLayout(saved)!;
  expect(Object.keys(decoded.panels).sort()).toEqual([...panelIds].sort());
  expect(decoded.panels.browser).toBeTruthy();
});

it("keeps an explicitly opened verification page selected when a sibling starts and the original finishes", async () => {
  const execution = (letter: string) => ({
    id: letter.repeat(48), session_id: "session-a", run_id: "run-a", generation: 2,
    step: "browser_click", control: "automatic", viewport: { width: 800, height: 600 },
  });
  const target = execution("a"), other = execution("b");
  const state = { available: true, error: "", executions: [target] };
  let changed: (value: typeof state) => void = () => {};
  window.zeekDesktop = { browser: { state: async () => state, onChanged: (fn: typeof changed) => {
    changed = fn;
    return () => {};
  } } } as never;
  const id = `agent-browser:${target.id}` as const;
  const { api } = mount({ id });
  await waitFor(() => expect(api.activePanel?.id).toBe(id));
  act(() => changed({ ...state, executions: [target, other] }));
  await waitFor(() => expect(api.getPanel(`agent-browser:${other.id}`)).toBeTruthy());
  expect(api.activePanel?.id).toBe(id);
  act(() => changed({ ...state, executions: [other] }));
  expect(api.activePanel?.id).toBe(id);
});

it("opens concurrent owned pages separately and excludes other sessions", async () => {
  const page = (id: string, session_id = "session-a") => ({
    id: id.repeat(48),
    session_id,
    run_id: "run-a",
    step: "browser_click",
    control: "automatic",
    viewport: { width: 1280, height: 720 },
  });
  window.zeekDesktop = {
    browser: {
      state: async () => ({
        available: true,
        error: "",
        executions: [page("a"), page("b"), page("c", "other")],
      }),
      onChanged: () => () => {},
    },
  } as never;
  const { api } = mount();
  await waitFor(() =>
    expect(api.getPanel(`agent-browser:${"b".repeat(48)}`)).toBeTruthy(),
  );
  expect(api.getPanel(`agent-browser:${"a".repeat(48)}`)).toBeTruthy();
  expect(api.getPanel(`agent-browser:${"c".repeat(48)}`)).toBeUndefined();
  expect(api.getPanel(`agent-browser:${"b".repeat(48)}`)!.group).not.toBe(
    api.getPanel("conversation")!.group,
  );
});

it("removes the obsolete fixed preview from an old layout while restoring its other panels", () => {
  const first = mount();
  const saved = first.api.toJSON();
  saved.panels.verification = {
    id: "verification",
    contentComponent: "studio",
  };
  const append = (node: typeof saved.grid.root): void => {
    if (Array.isArray(node.data)) node.data.forEach(append);
    else if (node.data.views.includes("browser")) {
      node.data.views.push("verification");
      node.data.activeView = "verification";
    }
  };
  append(saved.grid.root);
  first.unmount();
  localStorage.setItem(
    layoutStorageKey,
    JSON.stringify({
      version: 2,
      layout: saved,
      openPanels: [...panelIds, "verification"],
      activeInspector: "verification",
    }),
  );
  const { api } = mount();
  expect(api.getPanel("verification")).toBeUndefined();
  expect(api.panels.map((panel) => panel.id).sort()).toEqual(
    [...panelIds].sort(),
  );
});

it("keeps the main session as a fixed heading without tab or panel actions", async () => {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    () => new DOMRect(0, 0, 1100, 750),
  );
  const { api } = mount();
  const main = api.getPanel("conversation")!;
  await waitFor(() =>
    expect(screen.getByRole("heading", { name: "Main session" })).toBeTruthy(),
  );
  expect(within(main.group.element).queryByRole("tab")).toBeNull();
  expect(
    within(main.group.element).queryByRole("button", { name: "Panel actions" }),
  ).toBeNull();
  expect(main.group.api.locked).toBe("no-drop-target");
  const original = main.group;
  act(() => movePanel(api, "conversation", "float"));
  expect(main.group).toBe(original);
  expect(main.api.location.type).toBe("grid");
});

it("never offers the main session as a merge target", () => {
  const { api } = mount();
  const inspector = api.getPanel("changes")!.group.element;
  fireEvent.click(
    within(inspector).getByRole("button", { name: "Panel actions" }),
  );
  expect(
    screen.queryByRole("option", {
      name: /Merge with: (Main session|Conversation)/,
    }),
  ).toBeNull();
});

it("lists only inspector panels in the layout menu while keeping the fixed main session", () => {
  const { api } = mount();
  fireEvent.click(screen.getByRole("button", { name: "Panel layout" }));
  expect(screen.queryByRole("option", { name: "Main session" })).toBeNull();
  expect(
    screen.getAllByRole("option").map((option) => option.textContent),
  ).toEqual([
    "Changes",
    "Context",
    "Trace",
    "Checkpoints",
    "Browser",
    "Verification preview",
    "Restore default layout",
  ]);
  expect(api.getPanel("conversation")).toBeTruthy();
});

it("removes the retired process tab from saved layouts without resetting other panels", () => {
  const first = mount();
  act(() => {
    first.api.getPanel("context")!.api.close();
    movePanel(first.api, "trace", "float");
    first.api.getPanel("browser")!.api.setActive();
  });
  const layout = first.api.toJSON();
  layout.panels.processes = { ...layout.panels.browser, title: "Processes" };
  delete layout.panels.browser;
  const legacy = JSON.stringify(
    {
      version: 2,
      layout,
      openPanels: first.api.panels.map((panel) => panel.id),
      activeInspector: "processes",
    },
    (_, value) => (value === "browser" ? "processes" : value),
  );
  first.unmount();
  localStorage.setItem(layoutStorageKey, legacy);
  const { api } = mount();
  expect(api.getPanel("processes")).toBeUndefined();
  expect(api.getPanel("context")).toBeUndefined();
  expect(api.getPanel("trace")!.api.location.type).toBe("floating");
  expect(api.getPanel("checkpoints")).toBeTruthy();
});

it("separates legacy inspection tabs from the main session when restoring", () => {
  const first = mount();
  act(() => {
    first.api
      .getPanel("trace")!
      .api.moveTo({ group: first.api.getPanel("conversation")!.group });
    saveLayout(first.api);
  });
  first.unmount();
  const { api } = mount();
  expect(
    api.getPanel("conversation")!.group.panels.map((panel) => panel.id),
  ).toEqual(["conversation"]);
  expect(api.getPanel("trace")!.group).not.toBe(
    api.getPanel("conversation")!.group,
  );
  expect(api.panels.map((panel) => panel.id).sort()).toEqual(
    [...panelIds].sort(),
  );
});

it.each(["columns", "rows"] as const)(
  "lays out adjacent %s without reserving a visible gutter",
  (arrangement) => {
    const { api } = mount();
    if (arrangement === "rows")
      act(() => {
        for (const panel of [...api.getPanel("changes")!.group.panels]) {
          if (panel.id !== "changes") panel.api.close();
        }
        movePanel(api, "changes", "bottom");
      });
    expect(api.groups).toHaveLength(2);
    const extent = api.groups.reduce(
      (total, group) =>
        total +
        (arrangement === "columns" ? group.api.width : group.api.height),
      0,
    );
    expect(extent).toBe(arrangement === "columns" ? api.width : api.height);
  },
);

it.each(["columns", "nested"])(
  "keeps exact panel sizes across repeated %s restoration at the same viewport",
  (arrangement) => {
    let current = mount();
    act(() => current.api.getPanel("changes")!.api.setSize({ width: 297 }));
    if (arrangement === "nested")
      act(() => {
        movePanel(current.api, "trace", "top");
        current.api.getPanel("trace")!.api.setSize({ height: 231 });
      });
    const sizes = () =>
      panelIds.map((id) => {
        const panel = current.api.getPanel(id)!;
        return [panel.group.api.width, panel.group.api.height];
      });
    const expected = sizes();
    for (let count = 0; count < 3; count++) {
      act(() => window.dispatchEvent(new Event("pagehide")));
      current.unmount();
      current = mount();
      expect(sizes()).toEqual(expected);
    }
  },
);

it("restores an existing gapped layout without losing panels or the selected inspector", () => {
  const first = mount();
  act(() => {
    first.api.updateOptions({
      theme: {
        name: "studio",
        className: "dockview-theme-studio",
        gap: 4,
      },
    });
    first.api.getPanel("changes")!.api.setSize({ width: 297 });
    first.api.getPanel("trace")!.api.setActive();
    window.dispatchEvent(new Event("pagehide"));
  });
  first.unmount();
  const { api } = mount();
  expect(api.panels.map((panel) => panel.id).sort()).toEqual(
    [...panelIds].sort(),
  );
  expect(api.getPanel("trace")!.api.isVisible).toBe(true);
  expect(api.groups.reduce((total, group) => total + group.api.width, 0)).toBe(
    api.width,
  );
  expect(api.getPanel("trace")!.api.width).toBeCloseTo(297, -1);
});

it("offers the detailed Trace panel instead of the old Output panel", () => {
  mount();
  expect(screen.queryByText("Trace")).not.toBeNull();
  expect(screen.queryByText("Output")).toBeNull();
});

it("does not offer or restore the removed execution details panel", () => {
  const { api } = mount();
  expect(screen.queryByText("Run details")).toBeNull();
  expect(api.getPanel("run")).toBeUndefined();
  const saved = api.toJSON();
  saved.panels.run = { id: "run", contentComponent: "studio" };
  expect(
    decodeLayout(
      JSON.stringify({
        version: 2,
        layout: saved,
        openPanels: ["conversation", "run"],
      }),
    ),
  ).toBeNull();
});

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
  act(() => api.getPanel("trace")!.api.setActive());
  const group = api.getPanel("trace")!.group;
  const strip = group.element.querySelector(".dv-tabs-container")!;
  // Dockview rechecks overflow after a microtask. jsdom does not derive scroll geometry from DOMRects.
  Object.defineProperties(strip, {
    clientWidth: { value: 100, configurable: true },
    scrollWidth: { value: 340, configurable: true },
  });
  fireEvent.scroll(strip);
  fireEvent.click(
    group.element.querySelector(".dv-tabs-overflow-dropdown-default")!,
  );
  const menu = document.querySelector<HTMLElement>(
    ".dv-tabs-overflow-container",
  )!;
  return { api, group, menu };
}

it("keeps all inspection tabs in one right sidebar by default", () => {
  const { api } = mount();
  expect(api.groups).toHaveLength(2);
  const sidebar = api.getPanel("changes")!.group;
  expect(sidebar.panels.map((panel) => panel.id)).toEqual(
    panelIds.filter((id) => id !== "conversation"),
  );
  expect(api.getPanel("conversation")!.group).not.toBe(sidebar);
});

it("collapses the inspector before the composer becomes narrow and peeks without resizing the conversation", async () => {
  const { api } = mount();
  const draft = screen.getByLabelText("Draft") as HTMLTextAreaElement;
  fireEvent.change(draft, {
    target: { value: "Keep this draft while resizing" },
  });
  act(() => api.layout(760, 600));
  await waitFor(() =>
    expect(api.getPanel("conversation")!.api.width).toBeGreaterThanOrEqual(750),
  );
  expect(api.getPanel("changes")!.group.api.isVisible).toBe(false);
  const toggle = screen.getByRole("button", { name: "Toggle inspector" });
  fireEvent.click(toggle);
  expect(api.getPanel("changes")!.api.isVisible).toBe(true);
  expect(api.getPanel("conversation")!.api.width).toBeGreaterThanOrEqual(750);
  expect(api.getPanel("changes")!.api.location.type).toBe("floating");
  act(() => api.getPanel("context")!.api.setActive());
  fireEvent.click(toggle);
  act(() => api.layout(1100, 750));
  await waitFor(() =>
    expect({
      width: api.width,
      location: api.getPanel("context")!.api.location.type,
      expanded: toggle.getAttribute("aria-expanded"),
    }).toEqual({ width: 1100, location: "grid", expanded: "true" }),
  );
  expect(api.getPanel("context")!.api.isVisible).toBe(true);
  expect(screen.getByLabelText("Draft")).toBe(draft);
  expect(draft.value).toBe("Keep this draft while resizing");
  await waitFor(() =>
    expect(
      decodeLayout(localStorage.getItem(layoutStorageKey))?.floatingGroups ||
        [],
    ).toHaveLength(0),
  );
});

it("opens hidden tabs by keyboard, navigates them and returns focus on Escape", async () => {
  const { group, menu } = mountOverflowMenu();
  const trigger = await within(group.element).findByRole("button", { name: "Hidden tabs" });
  fireEvent.keyDown(within(menu).getAllByRole("menuitem")[0], { key: "Escape" });
  expect(document.activeElement).toBe(trigger);
  expect(trigger.getAttribute("aria-expanded")).toBe("false");
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  const list = screen.getByRole("menu", { name: "Hidden tabs" });
  const options = within(list).getAllByRole("menuitem");
  expect(options.map(button => button.textContent)).toEqual([
    "Changes", "Context", "Trace", "Checkpoints", "New browser tab",
  ]);
  expect(document.activeElement).toBe(options[0]);
  fireEvent.keyDown(options[0], { key: "End" });
  expect(document.activeElement).toBe(options[4]);
  fireEvent.keyDown(options[4], { key: "ArrowUp" });
  expect(document.activeElement).toBe(options[3]);
  fireEvent.keyDown(options[3], { key: "Enter" });
  expect(group.activePanel?.id).toBe("checkpoints");
  expect(screen.queryByRole("menu", { name: "Hidden tabs" })).toBeNull();
});

it("closes an overflow panel and dismisses the menu without activating it", () => {
  const { api, group, menu } = mountOverflowMenu();
  fireEvent.click(
    within(menu).getByRole("button", { name: "Close panel: Checkpoints" }),
  );
  expect(api.getPanel("checkpoints")).toBeUndefined();
  expect(group.activePanel?.id).toBe("trace");
  expect(document.querySelector(".dv-tabs-overflow-container")).toBeNull();
});

it.each(["Enter", " "])("closes an overflow panel with the %j key", (key) => {
  const { api, group, menu } = mountOverflowMenu();
  const close = within(menu).getByRole("button", {
    name: "Close panel: Checkpoints",
  });
  act(() => close.focus());
  fireEvent.keyDown(close, { key });
  expect(api.getPanel("checkpoints")?.id).toBeUndefined();
  expect(group.activePanel?.id).toBe("trace");
  expect(document.querySelector(".dv-tabs-overflow-container")).toBeNull();
});

it("moves panels across groups, resizes and floats them, then restores that layout", async () => {
  const { api, unmount } = mount();
  expect(api.groups).toHaveLength(2);
  expect(api.panels.map((panel) => panel.id).sort()).toEqual(
    [...panelIds].sort(),
  );
  act(() => {
    movePanel(api, "trace", "left");
    api
      .getPanel("browser")!
      .api.moveTo({ group: api.getPanel("changes")!.group, index: 1 });
    api.getPanel("trace")!.api.setSize({ width: 230 });
    movePanel(api, "context", "float");
  });
  expect(api.getPanel("trace")!.group.id).not.toBe(
    api.getPanel("checkpoints")!.group.id,
  );
  expect(
    api.getPanel("changes")!.group.panels.map((panel) => panel.id),
  ).toEqual(["changes", "browser", "checkpoints"]);
  expect(api.getPanel("trace")!.api.width).toBeCloseTo(230, -1);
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
  ).toEqual(["changes", "browser", "checkpoints"]);
  const structure = (value: unknown) =>
    JSON.parse(
      JSON.stringify(value, (key, item) => (key === "size" ? undefined : item)),
    );
  expect(structure(restored.toJSON().grid.root)).toEqual(
    structure(state.grid.root),
  );
  expect(restored.getPanel("trace")!.api.width).toBeCloseTo(230, -1);
});

it("preserves an unsent draft during moves and reset, and reopens a closed tool from the layout menu", () => {
  const { api } = mount();
  const draft = screen.getByLabelText("Draft") as HTMLTextAreaElement;
  fireEvent.change(draft, { target: { value: "Keep this unsent message" } });
  act(() => {
    movePanel(api, "changes", "bottom");
    movePanel(api, "trace", "float");
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Close panel: Checkpoints" }),
  );
  expect(api.getPanel("checkpoints")).toBeUndefined();
  fireEvent.click(screen.getByRole("button", { name: "Panel layout" }));
  fireEvent.click(screen.getByRole("option", { name: "Checkpoints" }));
  expect(api.getPanel("checkpoints")!.api.isVisible).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Panel layout" }));
  fireEvent.click(
    screen.getByRole("option", { name: "Restore default layout" }),
  );
  expect(api.groups).toHaveLength(2);
  expect(api.toJSON().floatingGroups || []).toHaveLength(0);
  expect(screen.getByLabelText("Draft")).toBe(draft);
  expect(draft.value).toBe("Keep this unsent message");
  expect(
    screen.queryByRole("button", { name: "Close panel: Conversation" }),
  ).toBeNull();
});

it("offers keyboard-operable placement, grouping and floating actions for each active panel", () => {
  const { api } = mount();
  act(() => api.getPanel("trace")!.api.setActive());
  const menu = () => {
    const group = api.getPanel("trace")!.group.element;
    fireEvent.click(
      group.querySelector<HTMLButtonElement>('[aria-label="Panel actions"]')!,
    );
  };
  menu();
  fireEvent.click(screen.getByRole("option", { name: "Dock top" }));
  expect(api.getPanel("trace")!.group.id).not.toBe(
    api.getPanel("checkpoints")!.group.id,
  );
  menu();
  fireEvent.click(screen.getByRole("option", { name: "Float panel" }));
  expect(api.getPanel("trace")!.api.location.type).toBe("floating");
  menu();
  expect(
    screen.queryByRole("option", { name: "Merge with: Main session" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("option", { name: /Merge with: Changes/ }));
  expect(api.getPanel("trace")!.group.id).toBe(
    api.getPanel("changes")!.group.id,
  );
});

it("recovers from broken saved layouts and refuses unknown panels and external windows", () => {
  expect(decodeLayout("{broken")).toBeNull();
  const first = mount();
  const saved = { version: 1, layout: first.api.toJSON() };
  first.unmount();
  expect(decodeLayout(JSON.stringify({ ...saved, version: 9 }))).toBeNull();
  for (const openPanels of [
    ["unknown"],
    ["context"],
    ["conversation", "conversation"],
  ])
    expect(
      decodeLayout(JSON.stringify({ ...saved, version: 2, openPanels })),
    ).toBeNull();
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
  expect(restored.panels).toHaveLength(panelIds.length);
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

it("restores custom split columns after temporarily collecting their tools in the sidebar", async () => {
  const { api } = mount();
  act(() => {
    movePanel(api, "changes", "left");
    api.layout(564, 470);
  });
  await waitFor(() =>
    expect(api.getPanel("conversation")!.api.width).toBeGreaterThanOrEqual(560),
  );
  expect(api.getPanel("changes")!.group).toBe(api.getPanel("context")!.group);
  act(() => api.layout(1100, 750));
  await waitFor(() =>
    expect(api.getPanel("changes")!.group).not.toBe(
      api.getPanel("context")!.group,
    ),
  );
});

it("keeps a manually hidden inspector closed after a narrow-window round trip", async () => {
  const { api } = mount();
  const toggle = screen.getByRole("button", { name: "Toggle inspector" });
  fireEvent.click(toggle);
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  act(() => api.layout(760, 600));
  await waitFor(() =>
    expect(api.getPanel("conversation")!.api.width).toBeGreaterThanOrEqual(750),
  );
  act(() => api.layout(1100, 750));
  await waitFor(() =>
    expect(api.getPanel("conversation")!.api.width).toBeGreaterThanOrEqual(
      1090,
    ),
  );
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(toggle);
  expect(api.getPanel("changes")!.api.location.type).toBe("grid");
});

it("resets the default tool selection while the inspector is collapsed", async () => {
  const { api } = mount();
  act(() => api.getPanel("context")!.api.setActive());
  act(() => api.layout(760, 600));
  await waitFor(() =>
    expect(api.getPanel("conversation")!.api.width).toBeGreaterThanOrEqual(750),
  );
  fireEvent.click(screen.getByRole("button", { name: "Panel layout" }));
  fireEvent.click(
    screen.getByRole("option", { name: "Restore default layout" }),
  );
  act(() => api.layout(1100, 750));
  await waitFor(() =>
    expect(api.getPanel("changes")!.api.location.type).toBe("grid"),
  );
  expect(api.getPanel("changes")!.group.activePanel?.id).toBe("changes");
});

it("persists tools reopened in compact view without persisting the temporary floating layout", async () => {
  const { api, unmount } = mount();
  act(() => api.getPanel("context")!.api.close());
  act(() => api.layout(760, 600));
  await waitFor(() =>
    expect(api.getPanel("conversation")!.api.width).toBeGreaterThanOrEqual(750),
  );
  fireEvent.click(screen.getByRole("button", { name: "Panel layout" }));
  fireEvent.click(screen.getByRole("option", { name: "Context" }));
  await waitFor(() =>
    expect(api.getPanel("context")!.group.api.isVisible).toBe(true),
  );
  act(() => window.dispatchEvent(new Event("pagehide")));
  expect(
    decodeLayout(localStorage.getItem(layoutStorageKey))?.floatingGroups || [],
  ).toHaveLength(0);
  unmount();
  const restored = mount().api;
  await waitFor(() =>
    expect(restored.getPanel("context")!.api.location.type).toBe("grid"),
  );
  expect(restored.getPanel("context")!.api.isVisible).toBe(true);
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

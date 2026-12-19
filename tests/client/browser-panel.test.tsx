// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AgentBrowserPanel } from "../../apps/studio/src/features/browser/AgentBrowserPanel";
import { PreferencesProvider } from "../../apps/studio/src/preferences";

afterEach(() => {
  cleanup();
  delete window.zeekDesktop;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
});

function renderPreview(zoomFactor = () => 1, display = vi.fn().mockResolvedValue(undefined)) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) =>
    window.setTimeout(() => callback(0), 0),
  );
  vi.stubGlobal("cancelAnimationFrame", (id: number) => clearTimeout(id));
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(200);
  const panelBounds = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
    x: 100,
    y: 100,
    left: 100,
    top: 100,
    width: 300,
    height: 200,
    right: 400,
    bottom: 300,
    toJSON: () => ({}),
  });
  const id = "a".repeat(48);
  const inspect = vi.fn().mockResolvedValue(undefined);
  window.zeekDesktop = {
    browser: {
      zoomFactor,
      state: async () => ({
        available: true,
        error: "",
        executions: [
          {
            id: "b".repeat(48),
            session_id: "s1",
            run_id: "r1",
            step: "browser_click",
            control: "automatic",
            viewport: { width: 1280, height: 720 },
          },
          {
            id,
            session_id: "s1",
            run_id: "r1",
            step: "browser_click",
            control: "automatic",
            viewport: { width: 1280, height: 720 },
            entry_path: "fixture/index.html",
          },
        ],
      }),
      display,
      inspect,
      onChanged: () => () => {},
    },
  } as never;
  const { container } = render(
    <PreferencesProvider>
      <button className="dv-tab">Dock header</button>
      <AgentBrowserPanel
        sessionId="s1"
        executionId={id}
        onTitle={() => {}}
        onNewTab={() => {}}
      />
    </PreferencesProvider>,
  );
  const surface = container.querySelector<HTMLDivElement>(".browser-panel-surface")!;
  return { display, inspect, id, panelBounds, surface };
}

it("keeps a live page visible beside a toolbar tooltip and hides it when the tooltip covers the page", async () => {
  const { id, surface, display } = renderPreview();
  const placement = { sessionId: "s1", executionId: id, rectangle: { x: 100, y: 100, width: 300, height: 200 } };
  await waitFor(() => expect(display).toHaveBeenCalledWith(expect.objectContaining(placement)));
  const tip = document.createElement("div");
  tip.setAttribute("role", "tooltip");
  let bounds = new DOMRect(10, 20, 60, 30);
  tip.getBoundingClientRect = () => bounds;
  document.body.append(tip);
  surface.scrollLeft = 20;
  fireEvent.scroll(surface);
  try {
    await waitFor(() => expect(display).toHaveBeenLastCalledWith({ ...placement, offset: { x: 20, y: 0 } }));
    bounds = new DOMRect(90, 110, 60, 30);
    tip.style.left = "90px";
    await waitFor(() => expect(display).toHaveBeenLastCalledWith(expect.objectContaining({
      sessionId: "s1", executionId: id, rectangle: undefined,
    })));
  } finally {
    tip.remove();
  }
  await waitFor(() => expect(display).toHaveBeenLastCalledWith({ ...placement, offset: { x: 20, y: 0 } }));
});

it("waits for native placement before inspection and shows a rejection beside the live page", async () => {
  let acknowledge!: () => void;
  const placed = new Promise<void>(resolve => { acknowledge = resolve; });
  const { display, inspect, id } = renderPreview(() => 1, vi.fn().mockReturnValue(placed));
  const button = await screen.findByRole("button", { name: "Inspect manually" }) as HTMLButtonElement;
  await waitFor(() => expect(display).toHaveBeenCalledWith(expect.objectContaining({
    rectangle: expect.any(Object), executionId: id,
  })));
  expect(button.disabled).toBe(true);
  acknowledge();
  await waitFor(() => expect(button.disabled).toBe(false));
  inspect.mockRejectedValueOnce(new Error("This inspection has ended."));
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toBe("This inspection has ended.");
  fireEvent.click(button);
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(inspect).toHaveBeenLastCalledWith({ sessionId: "s1", executionId: id }, false);
});

it("clears a failed placement after the host displays the resized page", async () => {
  let attempts = 0;
  const display = vi.fn(async ({ rectangle }) => {
    if (rectangle && ++attempts === 1) throw new Error("Window bounds changed.");
  });
  renderPreview(() => 1, display);
  expect((await screen.findByRole("alert")).textContent).toBe("Window bounds changed.");
  fireEvent(window, new Event("resize"));
  await waitFor(() => expect(attempts).toBe(2));
  expect(screen.queryByRole("alert")).toBeNull();
  expect((screen.getByRole("button", { name: "Inspect manually" }) as HTMLButtonElement).disabled).toBe(false);
});

it("hides native preview while docking or showing a modal and restores only the owning session", async () => {
  const { display, id } = renderPreview();
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({ executionId: id }),
    ),
  );
  expect(
    (
      screen.getByRole("textbox", {
        name: "Browser address",
      }) as HTMLInputElement
    ).value,
  ).toBe("fixture/index.html");
  fireEvent.pointerDown(screen.getByText("Dock header"));
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({ executionId: id, rectangle: undefined }),
    ),
  );
  fireEvent.pointerUp(window);
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({ executionId: id }),
    ),
  );
  const modal = document.createElement("div");
  modal.setAttribute("role", "dialog");
  document.body.append(modal);
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({ executionId: id, rectangle: undefined }),
    ),
  );
  modal.remove();
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({ sessionId: "s1", executionId: id }),
    ),
  );
  const toasts = document.createElement("div");
  toasts.className = "toast-region";
  toasts.innerHTML = '<div class="toast">Notification</div>';
  document.body.append(toasts);
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({ executionId: id, rectangle: undefined }),
    ),
  );
  toasts.remove();
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({
        executionId: id,
        rectangle: expect.any(Object),
      }),
    ),
  );
  const tooltip = document.createElement("div");
  tooltip.setAttribute("role", "tooltip");
  document.body.append(tooltip);
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({ executionId: id, rectangle: undefined }),
    ),
  );
  tooltip.remove();
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({
        executionId: id,
        rectangle: expect.any(Object),
      }),
    ),
  );
  const bounds = display.mock.lastCall?.[0];
  display.mockClear();
  fireEvent(window, new Event("resize"));
  await waitFor(() => expect(display).toHaveBeenCalledWith(bounds));
});

it("keeps the original viewport scrollable across Studio zoom changes without hiding the inspected page", async () => {
  let zoom = 1.25;
  const { display, surface } = renderPreview(() => zoom);
  const spacerWidth = () => (surface.firstElementChild as HTMLElement | null)?.style.width;
  await waitFor(() => expect(spacerWidth()).toBe("1024px"));
  display.mockClear();
  surface.scrollLeft = 64;
  surface.scrollTop = 40;
  fireEvent.scroll(surface);
  await waitFor(() => expect(display).toHaveBeenLastCalledWith(expect.objectContaining({
    rectangle: { x: 100, y: 100, width: 300, height: 200 }, offset: { x: 64, y: 40 },
  })));
  expect(display.mock.calls.every(([request]) => request.rectangle)).toBe(true);
  zoom = 0.8;
  fireEvent(window, new Event("resize"));
  await waitFor(() => expect(spacerWidth()).toBe("1600px"));
});

it("clips a partly offscreen panel at its trailing edge and skips the cropped source pixels", async () => {
  const { display, panelBounds } = renderPreview();
  panelBounds.mockReturnValue(new DOMRect(-25.5, 10.5, 300, 200));
  fireEvent(window, new Event("resize"));
  await waitFor(() => expect(display).toHaveBeenLastCalledWith(expect.objectContaining({
    rectangle: { x: 0, y: 11, width: 274, height: 199 }, offset: { x: 26, y: 1 },
  })));
});

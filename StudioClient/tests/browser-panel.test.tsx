// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AgentBrowserPanel } from "../src/features/browser/AgentBrowserPanel";
import { PreferencesProvider } from "../src/preferences";

afterEach(() => {
  cleanup();
  delete window.zeekDesktop;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
});

function renderPreview(zoomFactor = () => 1) {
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
  const display = vi.fn().mockResolvedValue(undefined);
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
      inspect: vi.fn(),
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
  return { display, id, panelBounds, surface: container.querySelector<HTMLDivElement>(".browser-panel-surface")! };
}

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

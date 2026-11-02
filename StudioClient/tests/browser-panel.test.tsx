// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { VerificationBrowserPanel } from "../src/features/browser/VerificationBrowserPanel";
import { PreferencesProvider } from "../src/preferences";

afterEach(() => {
  cleanup();
  delete window.zeekDesktop;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
});

it("hides native preview while docking or showing a modal and restores only the owning session", async () => {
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
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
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
      state: async () => ({
        available: true,
        error: "",
        executions: [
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
  render(
    <PreferencesProvider>
      <button className="dv-tab">Dock header</button>
      <VerificationBrowserPanel sessionId="s1" />
    </PreferencesProvider>,
  );
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({ executionId: id }),
    ),
  );
  expect(screen.getByText("fixture/index.html")).toBeTruthy();
  fireEvent.pointerDown(screen.getByText("Dock header"));
  await waitFor(() =>
    expect(display).toHaveBeenLastCalledWith(
      expect.objectContaining({ executionId: null }),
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
      expect.objectContaining({ executionId: null }),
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
      expect.objectContaining({ executionId: null }),
    ),
  );
  toasts.remove();
});

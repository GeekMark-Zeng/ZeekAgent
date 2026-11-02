// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { BrowserPanel } from "../src/features/browser/BrowserPanel";
import { PreferencesProvider } from "../src/preferences";
import type { BrowserTabState } from "../desktop/browser/tab-contract";

afterEach(() => {
  cleanup();
  delete window.zeekDesktop;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
});

it("navigates only its own tab and opens a new tab without submitting the address again", async () => {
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
    setTimeout(() => callback(0), 0),
  );
  vi.stubGlobal("cancelAnimationFrame", (id: number) => clearTimeout(id));
  const tab: BrowserTabState = {
    id: "browser",
    title: "Example",
    url: "https://example.com/",
    loading: false,
    error: "",
    canGoBack: true,
    canGoForward: false,
  };
  const request = vi.fn().mockResolvedValue({ tabs: [tab] });
  window.zeekDesktop = {
    browsing: { request, onChanged: () => () => {} },
  } as never;
  const onNewTab = vi.fn();
  const onTitle = vi.fn();
  render(
    <PreferencesProvider>
      <BrowserPanel tabId="browser" onNewTab={onNewTab} onTitle={onTitle} />
    </PreferencesProvider>,
  );
  const input = await screen.findByRole("textbox", { name: "Browser address" });
  await waitFor(() =>
    expect((input as HTMLInputElement).value).toBe("https://example.com/"),
  );
  fireEvent.focus(input);
  fireEvent.change(input, { target: { value: "https://example.org/next" } });
  fireEvent.submit(input.closest("form")!);
  expect(request).toHaveBeenCalledWith({
    action: "navigate",
    id: "browser",
    url: "https://example.org/next",
  });
  const navigationCalls = () =>
    request.mock.calls.filter(([value]) => value.action === "navigate");
  fireEvent.click(screen.getByRole("button", { name: "New tab" }));
  expect(onNewTab).toHaveBeenCalledOnce();
  expect(navigationCalls()).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
  expect(request).toHaveBeenCalledWith({ action: "back", id: "browser" });
  expect(navigationCalls()).toHaveLength(1);
  expect(onTitle).toHaveBeenCalledWith("Example", "https://example.com/");
});

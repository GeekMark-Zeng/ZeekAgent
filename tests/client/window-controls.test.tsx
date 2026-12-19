// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import translations from "../../packages/design-system/locales/studio.zh.json";
const runtime = vi.hoisted(() => ({
  desktop: true,
  maximized: false,
  resized: undefined as (() => void) | undefined,
  minimize: vi.fn(),
  toggleMaximize: vi.fn(),
  close: vi.fn(),
  stop: vi.fn(),
  current: vi.fn(),
}));

vi.mock("../../packages/desktop-bridge/channel-client", () => ({
  desktopWindow: () => runtime.desktop ? runtime.current() : null,
}));
import { WindowControls } from "../../apps/studio/src/WindowControls";
import { PreferencesProvider } from "../../apps/studio/src/preferences";

beforeEach(() => {
  runtime.desktop = true;
  runtime.maximized = false;
  runtime.minimize.mockResolvedValue(undefined);
  runtime.close.mockResolvedValue(undefined);
  runtime.toggleMaximize.mockImplementation(async () => {
    runtime.maximized = !runtime.maximized;
  });
  runtime.current.mockReturnValue({
    minimize: runtime.minimize,
    close: runtime.close,
    toggleMaximize: runtime.toggleMaximize,
    isMaximized: async () => runtime.maximized,
    onResized: async (callback: () => void) => {
      runtime.resized = callback;
      return runtime.stop;
    },
  });
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
});
function setup(onError = vi.fn()) {
  const view = render(
    <PreferencesProvider>
      <WindowControls onError={onError} />
    </PreferencesProvider>,
  );
  return { ...view, onError };
}
it("minimizes through the native window API", async () => {
  setup();
  fireEvent.click(screen.getByRole("button", { name: "Minimize window" }));
  await waitFor(() => expect(runtime.minimize).toHaveBeenCalledOnce());
});
it("updates the restore action after maximizing and after a native resize", async () => {
  setup();
  fireEvent.click(screen.getByRole("button", { name: "Maximize window" }));
  await screen.findByRole("button", { name: "Restore window" });
  expect(runtime.toggleMaximize).toHaveBeenCalledOnce();
  await act(async () => {
    runtime.maximized = false;
    runtime.resized?.();
  });
  expect(screen.getByRole("button", { name: "Maximize window" })).toBeTruthy();
});
it("uses normal window close so the existing Sidecar exit handler can run", async () => {
  setup();
  fireEvent.click(screen.getByRole("button", { name: "Close window" }));
  await waitFor(() => expect(runtime.close).toHaveBeenCalledOnce());
  expect(runtime.toggleMaximize).not.toHaveBeenCalled();
});
it("reports native action failures and allows retry", async () => {
  runtime.minimize.mockRejectedValueOnce(new Error("Native permission denied"));
  const { onError } = setup();
  fireEvent.click(screen.getByRole("button", { name: "Minimize window" }));
  await waitFor(() =>
    expect(onError).toHaveBeenCalledWith("Error: Native permission denied"),
  );
  expect(
    (
      screen.getByRole("button", {
        name: "Minimize window",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(false);
});
it("keeps localized tooltips and native controls outside drag regions", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  const { unmount } = setup();
  await act(async () => {});
  const minimize = screen.getByRole("button", {
    name: translations["Minimize window"],
  });
  expect(minimize.dataset.tooltip).toBe(translations["Minimize window"]);
  expect(minimize.closest('[data-desktop-drag-region="false"]')).toBeTruthy();
  unmount();
  expect(runtime.stop).toHaveBeenCalledOnce();
});
it("does not expose window commands in ordinary browser previews", () => {
  runtime.desktop = false;
  const { container } = setup();
  expect(container.innerHTML).toBe("");
  expect(runtime.current).not.toHaveBeenCalled();
});

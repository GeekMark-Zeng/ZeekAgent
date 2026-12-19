// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ResizableInspector } from "../../apps/studio/src/features/shared/ResizableInspector";
vi.mock("../../apps/studio/src/preferences", () => ({
  usePreferences: () => ({ preferences: { language: "en" } }),
}));
beforeEach(() => localStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const renderPanel = () =>
  render(
    <div>
      <ResizableInspector>
        <span>Node properties</span>
      </ResizableInspector>
    </div>,
  );

it("resizes with arrow keys, clamps at both limits and restores the saved width", () => {
  const view = renderPanel();
  const handle = screen.getByRole("separator", {
    name: "Resize node properties",
  });
  fireEvent.keyDown(handle, { key: "ArrowLeft" });
  expect(handle.getAttribute("aria-valuenow")).toBe("352");
  fireEvent.keyDown(handle, { key: "Home" });
  fireEvent.keyDown(handle, { key: "ArrowRight" });
  expect(handle.getAttribute("aria-valuenow")).toBe("260");
  fireEvent.keyDown(handle, { key: "End" });
  fireEvent.keyDown(handle, { key: "ArrowLeft" });
  expect(handle.getAttribute("aria-valuenow")).toBe("720");
  view.unmount();
  renderPanel();
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe(
    "720",
  );
});

it("expands leftward while dragging and double-clicks back to the default width", () => {
  class Pointer extends MouseEvent {
    readonly pointerId = 1;
  }
  vi.stubGlobal("PointerEvent", Pointer);
  renderPanel();
  const handle = screen.getByRole("separator");
  handle.setPointerCapture = vi.fn();
  handle.releasePointerCapture = vi.fn();
  fireEvent.pointerDown(handle, { button: 0, clientX: 900 });
  fireEvent.pointerMove(handle, { clientX: 700 });
  expect(handle.getAttribute("aria-valuenow")).toBe("528");
  fireEvent.pointerUp(handle, { clientX: 700 });
  expect(
    screen
      .getByRole("complementary")
      .style.getPropertyValue("--inspector-width"),
  ).toBe("528px");
  fireEvent.doubleClick(handle);
  expect(handle.getAttribute("aria-valuenow")).toBe("328");
});

it("fits a saved inspector alongside the requested reading width without overwriting the preference", () => {
  const measure = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 820, 800));
  localStorage.setItem("directory-inspector", "620");
  try {
    render(<div><ResizableInspector storageKey="directory-inspector" minContentWidth={460}>
      <span>Objective status</span>
    </ResizableInspector></div>);
    expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe("360");
    expect(localStorage.getItem("directory-inspector")).toBe("620");
  } finally { measure.mockRestore(); }
});

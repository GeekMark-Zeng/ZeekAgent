// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { SessionReasoningControl } from "../../apps/studio/src/features/conversation/SessionReasoningControl";
import type { RecordValue } from "../../packages/client-core/records";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

function setup(
  profile: RecordValue = {
    reasoning: true,
    reasoning_effort_levels: ["low", "high"],
  },
  effort = "",
  protocol?: string,
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const change = vi.fn();
  const view = (disabled = false, current = effort) => (
    <PreferencesProvider>
      <SessionReasoningControl
        profile={{ name: "test-model", ...profile }}
        effort={current}
        protocol={protocol}
        disabled={disabled}
        onChange={change}
      />
    </PreferencesProvider>
  );
  const result = render(view());
  return {
    ...result,
    change,
    view,
    slider: screen.getByRole("slider", {
      name: "Reasoning effort",
    }) as HTMLInputElement,
  };
}

it("discards an interrupted drag without saving on blur", () => {
  const { slider, change } = setup();
  fireEvent.change(slider, { target: { value: "2" } });
  expect(slider.getAttribute("aria-valuetext")).toBe("High");
  fireEvent.pointerCancel(slider);
  fireEvent.blur(slider);
  expect(slider.getAttribute("aria-valuetext")).toBe("Model default");
  expect(change).not.toHaveBeenCalled();
});

it("cancels an uncommitted keyboard adjustment on Escape", () => {
  const { slider, change } = setup();
  fireEvent.change(slider, { target: { value: "1" } });
  fireEvent.keyDown(slider, { key: "Escape" });
  fireEvent.blur(slider);
  expect(slider.value).toBe("0");
  expect(change).not.toHaveBeenCalled();
});

it("restores a rejected setting and allows retry after saving finishes", () => {
  const { slider, change, rerender, view } = setup(undefined, "low");
  fireEvent.change(slider, { target: { value: "2" } });
  fireEvent.pointerUp(slider);
  fireEvent.blur(slider);
  expect(change.mock.calls).toEqual([["high"]]);
  rerender(view(true));
  fireEvent.pointerUp(slider);
  expect(change).toHaveBeenCalledTimes(1);
  rerender(view(false));
  expect(slider.getAttribute("aria-valuetext")).toBe("Low");
  fireEvent.change(slider, { target: { value: "2" } });
  fireEvent.pointerUp(slider);
  expect(change.mock.calls).toEqual([["high"], ["high"]]);
});

it("keeps the current preview and keyboard focus while a setting is saving", () => {
  const { slider, change, rerender, view } = setup(undefined, "low");
  slider.focus();
  fireEvent.change(slider, { target: { value: "2" } });
  fireEvent.keyUp(slider, { key: "ArrowRight" });
  rerender(view(true));
  expect(slider.getAttribute("aria-disabled")).toBe("true");
  expect(fireEvent.keyDown(slider, { key: "ArrowLeft" })).toBe(false);
  fireEvent.change(slider, { target: { value: "0" } });
  fireEvent.keyUp(slider, { key: "Home" });
  expect(slider.getAttribute("aria-valuetext")).toBe("High");
  expect(change.mock.calls).toEqual([["high"]]);
  rerender(view(false, "high"));
  expect(document.activeElement).toBe(slider);
  fireEvent.change(slider, { target: { value: "1" } });
  fireEvent.keyUp(slider, { key: "ArrowLeft" });
  expect(change.mock.calls).toEqual([["high"], ["low"]]);
});

it("uses the Cohere protocol's none and enabled values when levels are undeclared", () => {
  const { slider, change } = setup({ reasoning: true }, "", "cohere_chat");
  expect(slider.max).toBe("2");
  fireEvent.change(slider, { target: { value: "1" } });
  fireEvent.keyUp(slider, { key: "ArrowRight" });
  expect(slider.getAttribute("aria-valuetext")).toBe("None");
  expect(change.mock.calls).toEqual([["none"]]);
});

it.each(["intensive", "constructor"])(
  "uses the declared custom level %s without requiring a text input",
  (level) => {
    const { slider, change } = setup({
      reasoning: true,
      reasoning_effort_levels: ["soft", level],
    });
    fireEvent.change(slider, { target: { value: "2" } });
    fireEvent.pointerUp(slider);
    expect(slider.getAttribute("aria-valuetext")).toBe(level);
    expect(change.mock.calls).toEqual([[level]]);
    expect(screen.queryByRole("textbox")).toBeNull();
  },
);

it("orders declared standard levels without adding unsupported choices", () => {
  const { slider, change } = setup({
    reasoning: true,
    reasoning_effort_levels: ["high", "low"],
  });
  expect(slider.max).toBe("2");
  fireEvent.change(slider, { target: { value: "1" } });
  fireEvent.pointerUp(slider);
  expect(slider.getAttribute("aria-valuetext")).toBe("Low");
  expect(change.mock.calls).toEqual([["low"]]);
});

it("displays an existing custom preference faithfully and can restore the default", () => {
  const { slider, change } = setup(undefined, "custom-level");
  expect(slider.getAttribute("aria-valuetext")).toBe("custom-level");
  expect(change).not.toHaveBeenCalled();
  fireEvent.change(slider, { target: { value: "0" } });
  fireEvent.keyUp(slider, { key: "Home" });
  expect(change.mock.calls).toEqual([[null]]);
});

it("positions an existing standard preference by strength when using common levels", () => {
  const { slider, change } = setup(
    { reasoning: true, reasoning_effort: "minimal" },
    "minimal",
  );
  expect(slider.value).toBe("1");
  expect(slider.getAttribute("aria-valuetext")).toBe("Minimal");
  fireEvent.change(slider, { target: { value: "4" } });
  fireEvent.pointerUp(slider);
  expect(change.mock.calls).toEqual([["high"]]);
});

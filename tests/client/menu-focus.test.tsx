// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MenuSelect } from "../../apps/studio/src/features/shared/MenuSelect";
import { readFileSync } from "node:fs";

const baseStyles = readFileSync("apps/studio/src/styles/base.css", "utf8");
const menuStyles = readFileSync("apps/studio/src/styles/composer-selection.css", "utf8");
const listStyles = readFileSync("apps/studio/src/styles/scrollable-lists.css", "utf8");

let style: HTMLStyleElement;
beforeEach(() => {
  style = document.createElement("style");
  // Emulate a fresh desktop document matching focus-visible on programmatic
  // focus. Resolve the theme color for jsdom's outline shorthand parser.
  style.textContent = `${baseStyles}\n${menuStyles}\n${listStyles}`
    .replaceAll(":focus-visible", ":focus")
    .replaceAll("var(--blue)", "#59beff")
    .replaceAll("var(--hover)", "#26323b")
    .replaceAll("var(--blue-soft)", "#203748");
  document.head.append(style);
});
afterEach(() => {
  cleanup();
  style.remove();
});
function show(action = false) {
  render(
    <MenuSelect
      label="Choices"
      icon="more"
      value={action ? "" : "first"}
      variant={action ? "action" : "select"}
      showHeading={!action}
      options={[
        { value: "first", label: "First" },
        { value: "second", label: "Second" },
      ]}
      onChange={vi.fn()}
    />,
  );
  return screen.getByRole("button", { name: "Choices" });
}
it("does not paint a keyboard outline on the automatically focused option after a mouse click", () => {
  fireEvent.click(show(), { detail: 1 });
  const first = screen.getByRole("option", { name: "First" });
  expect(first.matches("button:focus")).toBe(true);
  expect(getComputedStyle(first).outline).toBe("none");
});
it("retains a visible outline when keyboard navigation takes over after a mouse-opened menu", () => {
  fireEvent.click(show(), { detail: 1 });
  fireEvent.keyDown(screen.getByRole("option", { name: "First" }), {
    key: "ArrowDown",
  });
  const second = screen.getByRole("option", { name: "Second" });
  expect(second.matches("button:focus")).toBe(true);
  expect(getComputedStyle(second).outline).toBe("2px solid #59beff");
});
it("does not keep the automatically focused action painted as a hovered item", () => {
  fireEvent.click(show(true), { detail: 1 });
  const first = screen.getByRole("menuitem", { name: "First" });
  expect(first.matches("button:focus")).toBe(true);
  expect(getComputedStyle(first).backgroundColor).toBe("rgba(0, 0, 0, 0)");
});
it("removes the keyboard-only highlight when the pointer moves inside the menu", () => {
  fireEvent.click(show(true), { detail: 1 });
  fireEvent.keyDown(screen.getByRole("menuitem", { name: "First" }), {
    key: "ArrowDown",
  });
  const second = screen.getByRole("menuitem", { name: "Second" });
  expect(second.matches("button:focus")).toBe(true);
  expect(getComputedStyle(second).backgroundColor).toBe("rgb(38, 50, 59)");
  fireEvent.pointerMove(screen.getByRole("menuitem", { name: "First" }));
  expect(getComputedStyle(second).backgroundColor).toBe("rgba(0, 0, 0, 0)");
  expect(getComputedStyle(second).outline).toBe("none");
});
it("preserves the selected option fill during keyboard navigation", () => {
  fireEvent.keyDown(show(), { key: "ArrowDown" });
  const selected = screen.getByRole("option", { name: "First" });
  expect(selected.matches("button:focus")).toBe(true);
  expect(selected.getAttribute("aria-selected")).toBe("true");
  expect(getComputedStyle(selected).backgroundColor).toBe("rgb(32, 55, 72)");
});
it("keeps compact action-menu padding symmetric without reserving an empty scrollbar lane", () => {
  fireEvent.click(show(true), { detail: 1 });
  const options = screen.getByRole("menu");
  const computed = getComputedStyle(options);
  expect([
    computed.paddingTop,
    computed.paddingRight,
    computed.paddingBottom,
    computed.paddingLeft,
  ]).toEqual(["6px", "6px", "6px", "6px"]);
  expect(computed.scrollbarGutter).toBe("auto");
});

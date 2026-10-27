// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MenuSelect } from "../src/features/shared/MenuSelect";
import { readFileSync } from "node:fs";

const baseStyles = readFileSync("src/styles/base.css", "utf8");
const menuStyles = readFileSync("src/styles/composer-selection.css", "utf8");

let style: HTMLStyleElement;
beforeEach(() => {
  style = document.createElement("style");
  // Emulate a fresh desktop document matching focus-visible on programmatic
  // focus. Resolve the theme color for jsdom's outline shorthand parser.
  style.textContent = `${baseStyles}\n${menuStyles}`
    .replaceAll(":focus-visible", ":focus")
    .replaceAll("var(--blue)", "#59beff");
  document.head.append(style);
});
afterEach(() => {
  cleanup();
  style.remove();
});
function show() {
  render(
    <MenuSelect
      label="Choices"
      icon="more"
      value="first"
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

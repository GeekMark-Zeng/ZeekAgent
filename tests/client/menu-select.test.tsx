// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MenuSelect } from "../../apps/studio/src/features/shared/MenuSelect";
import { OverlaySuspended } from "../../apps/studio/src/features/shared/overlay-suspension";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
beforeEach(() => {
  const focus = HTMLElement.prototype.focus;
  vi.spyOn(HTMLElement.prototype, "focus").mockImplementation(function (
    this: HTMLElement,
    options?: FocusOptions,
  ) {
    // Match the browser: elements hidden during layout cannot receive focus.
    if (getComputedStyle(this).visibility !== "hidden")
      focus.call(this, options);
  });
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});
const options = [
  { value: "build", label: "Build" },
  { value: "disabled", label: "Unavailable", disabled: true },
  { value: "plan", label: "Plan", group: "Project" },
];
function show(searchable = false) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const select = vi.fn();
  const view = render(
    <PreferencesProvider>
      <div className="composer" style={{ overflow: "hidden" }}>
        <MenuSelect
          label="Agent mode"
          value="build"
          options={options}
          onChange={select}
          icon="code"
          searchLabel={searchable ? "Search models" : undefined}
        />
      </div>
    </PreferencesProvider>,
  );
  return { ...view, select };
}
it("renders outside the clipped composer and supports keyboard selection", () => {
  const { container, select } = show();
  const trigger = screen.getByRole("button", { name: "Agent mode" });
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  const list = screen.getByRole("listbox", { name: "Agent mode" });
  expect(list.parentElement?.style.width).toBe("260px");
  expect(container.querySelector(".composer")?.contains(list)).toBe(false);
  expect(document.activeElement).toBe(
    screen.getByRole("option", { name: "Build" }),
  );
  fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
  expect(document.activeElement).toBe(
    screen.getByRole("option", { name: "Plan" }),
  );
  fireEvent.keyDown(document.activeElement!, { key: "Enter" });
  expect(select).toHaveBeenCalledWith("plan");
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});
it("searches groups, displays empty results and restores focus on Escape", () => {
  show(true);
  const trigger = screen.getByRole("button", { name: "Agent mode" });
  fireEvent.click(trigger);
  const search = screen.getByRole("textbox", { name: "Search models" });
  expect(document.activeElement).toBe(search);
  fireEvent.change(search, { target: { value: "project" } });
  expect(screen.getAllByRole("option")).toHaveLength(1);
  expect(screen.getByRole("option", { name: "Plan" })).toBeTruthy();
  fireEvent.change(search, { target: { value: "missing" } });
  expect(screen.getByRole("status").textContent).toBe("No matching options.");
  fireEvent.keyDown(search, { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});
it("closes on outside interaction without making a selection", () => {
  const { select } = show();
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  fireEvent.pointerDown(document.body);
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(select).not.toHaveBeenCalled();
});

it("closes an open menu when its containing view suspends controls", () => {
  const select = vi.fn();
  const menu = (suspended: boolean) => <PreferencesProvider>
    <OverlaySuspended.Provider value={suspended}>
      <MenuSelect label="Mode" value="plan" options={options} onChange={select} icon="code" />
    </OverlaySuspended.Provider>
  </PreferencesProvider>;
  const view = render(menu(false));
  fireEvent.click(screen.getByRole("button"));
  expect(screen.getByRole("listbox")).toBeTruthy();
  view.rerender(menu(true));
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(select).not.toHaveBeenCalled();
});

it("keeps IME selection keys in the menu search field until the candidate is committed", () => {
  const { select } = show(true);
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  const field = screen.getByRole("textbox", { name: "Search models" });
  fireEvent.change(field, { target: { value: "Plan" } });
  for (const key of ["ArrowDown", "Escape", "Enter"]) {
    expect(fireEvent.keyDown(field, { key, keyCode: 229 })).toBe(true);
    expect(document.activeElement).toBe(field);
    expect(screen.getByRole("listbox")).toBeTruthy();
  }
  expect(select).not.toHaveBeenCalled();
  fireEvent.keyDown(field, { key: "Enter" });
  expect(select).toHaveBeenCalledWith("plan");
});

it("opens to the bottom right of the anchor when that space is available", () => {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      return this.classList.contains("menu-select-trigger")
        ? new DOMRect(100, 200, 24, 24)
        : new DOMRect(0, 0, 260, 80);
    },
  );
  show();
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  const popover = screen.getByRole("listbox").parentElement!;
  expect(popover.style.left).toBe("100px");
  expect(popover.style.top).toBe("232px");
});
it("does not select an option when Enter is part of IME composition", () => {
  const { select } = show(true);
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Search models" }), {
    key: "Enter",
    isComposing: true,
  });
  expect(select).not.toHaveBeenCalled();
  expect(screen.getByRole("listbox")).toBeTruthy();
});

it("dismisses on outside controls that stop pointer bubbling", () => {
  const { select } = show();
  render(
    <button onPointerDown={(event) => event.stopPropagation()}>Outside</button>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  fireEvent.pointerDown(screen.getByRole("button", { name: "Outside" }));
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(select).not.toHaveBeenCalled();
});

it("closes when the window loses focus without changing the value", () => {
  const { select } = show();
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  fireEvent(window, new Event("blur"));
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(select).not.toHaveBeenCalled();
});

it("does not repeat the trigger icon for options without reviewed icons", () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "Agent mode" }));
  for (const option of screen.getAllByRole("option"))
    expect(option.querySelector("[data-menu-icon]")).toBeNull();
});

it("uses a plain tooltip label when an action trigger has no selection", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <MenuSelect
        label="Panel actions"
        icon="more"
        value=""
        options={[]}
        onChange={vi.fn()}
      />
    </PreferencesProvider>,
  );
  expect(
    screen
      .getByRole("button", { name: "Panel actions" })
      .getAttribute("data-tooltip"),
  ).toBe("Panel actions");
});

it("uses the same bottom-right policy for wide sidebar selectors", () => {
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      return this.classList.contains("menu-select-trigger")
        ? {
            x: 82,
            y: 100,
            left: 82,
            right: 275,
            top: 100,
            bottom: 136,
            width: 193,
            height: 36,
            toJSON() {},
          }
        : {
            x: 0,
            y: 0,
            left: 0,
            right: 320,
            top: 0,
            bottom: 280,
            width: 320,
            height: 280,
            toJSON() {},
          };
    },
  );
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <MenuSelect
        label="Workspace filter"
        icon="folder"
        searchLabel="Search workspaces"
        value="build"
        options={options}
        onChange={vi.fn()}
      />
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Workspace filter" }));
  const popover = screen.getByRole("listbox").parentElement!;
  expect(popover.style.width).toBe("320px");
  expect(popover.style.left).toBe("82px");
  expect(popover.style.top).toBe("144px");
});

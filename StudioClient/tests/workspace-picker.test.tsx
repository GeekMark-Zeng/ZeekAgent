// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { WorkspacePicker } from "../src/features/workspaces/WorkspacePicker";
import { PreferencesProvider } from "../src/preferences";
import { translate } from "../src/i18n";

const workspaces = [
  { id: "alpha", name: "Test", root_path: "C:/Projects/Alpha" },
  { id: "beta", name: "Test", root_path: "C:/Projects/Beta" },
];
beforeEach(() =>
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  ),
);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

it("disables missing directories without changing the current workspace", () => {
  const onChange = vi.fn();
  render(
    <PreferencesProvider>
      <WorkspacePicker
        value="alpha"
        workspaces={workspaces}
        onChange={onChange}
        availability={{ alpha: "missing", beta: "available" }}
      />
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Workspace filter" }));
  const options = screen.getAllByRole("option");
  expect(options.at(-1)?.textContent).toContain("C:/Projects/Alpha");
  expect((options.at(-1) as HTMLButtonElement).disabled).toBe(true);
  expect(options.at(-1)?.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByText("Directory not found")).toBeTruthy();
  fireEvent.click(options.at(-1)!);
  expect(onChange).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "Search workspaces" }), {
    target: { value: "Alpha" },
  });
  fireEvent.keyDown(
    screen.getByRole("textbox", { name: "Search workspaces" }),
    { key: "Enter" },
  );
  expect(onChange).not.toHaveBeenCalled();
});

it("searches workspace paths and selects the exact workspace with the keyboard", () => {
  const onChange = vi.fn();
  render(
    <PreferencesProvider>
      <WorkspacePicker
        value="alpha"
        workspaces={workspaces}
        onChange={onChange}
      />
    </PreferencesProvider>,
  );
  const trigger = screen.getByRole("button", { name: "Workspace filter" });
  fireEvent.click(trigger);
  const search = screen.getByRole("textbox", { name: "Search workspaces" });
  fireEvent.change(search, { target: { value: "Beta" } });
  const options = screen.getAllByRole("option");
  expect(options).toHaveLength(1);
  expect(options[0].textContent).toContain("C:/Projects/Beta");
  fireEvent.keyDown(search, { key: "Enter" });
  expect(onChange).toHaveBeenCalledExactlyOnceWith("beta");
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(trigger);
});

it("keeps the current workspace when reselected and can return to all workspaces", () => {
  const onChange = vi.fn();
  render(
    <PreferencesProvider>
      <WorkspacePicker
        value="alpha"
        workspaces={workspaces}
        onChange={onChange}
      />
    </PreferencesProvider>,
  );
  const trigger = screen.getByRole("button", { name: "Workspace filter" });
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("option", { selected: true }));
  expect(onChange).not.toHaveBeenCalled();
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("option", { name: "All workspaces" }));
  expect(onChange).toHaveBeenCalledExactlyOnceWith("");
});

it("localizes fixed labels while keeping user workspace names unchanged", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  render(
    <PreferencesProvider>
      <WorkspacePicker
        value="build"
        workspaces={[
          { id: "build", name: "Build", root_path: "C:/Projects/Build" },
        ]}
        onChange={() => {}}
      />
    </PreferencesProvider>,
  );
  const trigger = screen.getByRole("button", {
    name: translate("Workspace filter", "zh-CN"),
  });
  expect(trigger.textContent).toBe("Build");
  fireEvent.click(trigger);
  expect(
    screen.getByRole("option", { name: "Build" }).getAttribute("aria-selected"),
  ).toBe("true");
  expect(
    screen.getByRole("option", { name: translate("All workspaces", "zh-CN") }),
  ).toBeTruthy();
  expect(
    screen.getByRole("textbox", {
      name: translate("Search workspaces", "zh-CN"),
    }),
  ).toBeTruthy();
});

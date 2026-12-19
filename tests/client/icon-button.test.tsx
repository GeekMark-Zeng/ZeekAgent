// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { IconButton } from "../../packages/design-system/ui";
import { PreferencesProvider } from "../../apps/studio/src/preferences";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

it("keeps the shared icon button styling when an animation class is supplied", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <IconButton
        icon="refresh"
        label="Refresh changes"
        className="change-refresh-loading"
      />
    </PreferencesProvider>,
  );
  const button = screen.getByRole("button", { name: "Refresh changes" });
  expect(button.classList.contains("icon-button")).toBe(true);
  expect(button.classList.contains("change-refresh-loading")).toBe(true);
});

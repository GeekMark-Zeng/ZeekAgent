// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { WorkflowPage } from "../src/features/workflows/WorkflowPage";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { translate } from "../src/i18n";

vi.mock("../src/features/workflows/WorkflowCanvas", () => ({
  WorkflowCanvas: () => null,
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
});

it("localizes workflow editor controls while keeping the document name unchanged", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  const t = (label: string) => translate(label, "zh-CN");
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext({ connected: false })}>
        <WorkflowPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByRole("textbox", { name: t("Workflow name") }),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: t("Workflow version") }));
  expect(screen.getByRole("option", { name: t("Current draft") })).toBeTruthy();
  fireEvent.keyDown(screen.getByRole("option", { name: t("Current draft") }), {
    key: "Escape",
  });
  expect(screen.getByRole("button", { name: t("Branch") })).toBeTruthy();
  expect(
    (
      screen.getByRole("textbox", {
        name: t("Workflow name"),
      }) as HTMLInputElement
    ).value,
  ).toBe("Untitled workflow");
});

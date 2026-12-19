// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { WorkflowPage } from "../../apps/studio/src/features/workflows/WorkflowPage";
import { newDocument } from "../../apps/studio/src/features/workflows/workflow-model";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { translate } from "../../packages/design-system/i18n";

vi.mock("../../apps/studio/src/features/workflows/WorkflowCanvas", () => ({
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

it("keeps an open workflow draft with its service even when workspace IDs match", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const view = (endpoint: string) => <PreferencesProvider>
    <ClientTestContext value={clientContext({ connected: false, workspaceId: "same-id", endpoint })}>
      <WorkflowPage />
    </ClientTestContext>
  </PreferencesProvider>;
  const name = () => screen.getByRole("textbox", { name: "Workflow name" }) as HTMLInputElement;
  const page = render(view("http://localhost:61001"));
  fireEvent.change(name(), { target: { value: "Service A release checklist" } });
  page.rerender(view("http://localhost:61002"));
  expect(name().value).toBe("Untitled workflow");
  fireEvent.change(name(), { target: { value: "Service B support checklist" } });
  page.rerender(view("http://localhost:61001"));
  expect(name().value).toBe("Service A release checklist");
});

it("recovers an unscoped older workflow only as an explicit local copy", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const before = newDocument();
  before.display = { name: "Legacy release checklist" };
  const older = JSON.stringify({ document: before, baseVersion: 87 });
  const key = "zeek-studio-workflow:current:draft";
  localStorage.setItem(key, older);
  localStorage.setItem(key + ":run", "previous-service-run");
  const client = clientContext({ connected: false, workspaceId: "current" });
  render(<PreferencesProvider><ClientTestContext value={client}><WorkflowPage /></ClientTestContext></PreferencesProvider>);
  const name = () => screen.getByRole("textbox", { name: "Workflow name" }) as HTMLInputElement;
  expect(name().value).toBe("Untitled workflow");
  fireEvent.change(name(), { target: { value: "Keep my current draft" } });
  fireEvent.click(screen.getByRole("button", { name: "Recover older local drafts" }));
  fireEvent.click(screen.getByRole("option", { name: "Legacy release checklist" }));
  expect(name().value).toBe("Legacy release checklist");
  expect(screen.getByRole("button", { name: "Run workflow" }).matches(":disabled")).toBe(true);
  expect(client.openAction).not.toHaveBeenCalled();
  expect(localStorage.getItem(key)).toBe(older);
  expect(localStorage.getItem(key + ":run")).toBe("previous-service-run");
  expect(Object.keys(localStorage).filter(k => k !== key + ":run" && localStorage.getItem(k) === "previous-service-run"))
    .toHaveLength(0);
  expect(Object.values(localStorage).some(value => value.includes("Keep my current draft"))).toBe(true);
  fireEvent.change(name(), { target: { value: "Edited recovered copy" } });
  fireEvent.click(screen.getByRole("button", { name: "Recover older local drafts" }));
  fireEvent.click(screen.getByRole("option", { name: "Legacy release checklist" }));
  expect(name().value).toBe("Edited recovered copy");
});

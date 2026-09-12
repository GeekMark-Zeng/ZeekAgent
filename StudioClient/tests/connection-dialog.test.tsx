// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ConnectionDialog } from "../src/features/shared/ConnectionDialog";
import { clientContext, ClientTestContext } from "./client-test-context";
import { PreferencesProvider } from "../src/preferences";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});
function setup() {
  vi.stubGlobal("isTauri", true);
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConnectionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}
it("starts the bundled service without submitting a manually selected URL", () => {
  const context = setup();
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  expect(context.connect).toHaveBeenCalledWith(undefined, "managed");
});
it("lets the user explicitly select an external service and submit its address", () => {
  const context = setup();
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "external" },
  });
  fireEvent.change(screen.getByRole("textbox"), {
    target: { value: "http://127.0.0.1:9123" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  expect(context.connect).toHaveBeenCalledWith(
    "http://127.0.0.1:9123",
    "external",
  );
  expect(
    screen.getByText("Studio does not start or stop external services."),
  ).toBeTruthy();
});

// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ConnectionDialog } from "../../apps/studio/src/features/shared/ConnectionDialog";
import { clientContext, ClientTestContext } from "./client-test-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ServiceError } from "../../packages/client-sdk/protocol";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});
function setup(connectionError: ServiceError | null = null) {
  vi.stubGlobal("zeekDesktop", {});
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    connectionError,
    connected: !connectionError,
  });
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
  fireEvent.click(screen.getByRole("button", { name: "Service mode" }));
  fireEvent.click(screen.getByRole("option", { name: "External service" }));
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

it("shows the preserved data directory when the bundled service cannot open its database", () => {
  const message =
    "This data directory cannot be opened by the current service. Existing files were preserved. Use a new data directory.";
  setup(
    new ServiceError({
      code: "sidecar_database_incompatible",
      message,
      retryable: false,
      details: {
        data_dir: "C:/studio/core-dev",
        log_path: "C:/studio/logs/core-dev.log",
      },
    }),
  );
  expect(screen.getByRole("alert").textContent).toBe(message);
  expect(screen.getByText("C:/studio/core-dev")).toBeTruthy();
  expect(screen.getByText("C:/studio/logs/core-dev.log")).toBeTruthy();
});

it("offers migration instructions without starting the service or modifying a database", () => {
  const command =
    "& 'C:/Studio/zeekagent-migrate.exe' --help";
  const context = setup(
    new ServiceError({
      code: "sidecar_database_incompatible",
      message: "Close Studio before migrating.",
      retryable: false,
      details: {
        data_dir: "C:/Studio/User's data",
        migration_help_command: command,
      },
    }),
  );
  expect(screen.getByRole("alert").textContent).toContain("Review the local database before starting Studio.");
  expect(screen.getByText(command).tagName).toBe("CODE");
  expect(context.connect).not.toHaveBeenCalled();
});

it.each([
  ["legacy", "This database needs offline migration."],
  ["paired", "Check the offline migration status."],
])("explains %s storage without claiming the help command performs a migration", (state, title) => {
  setup(new ServiceError({
    code: "sidecar_database_incompatible",
    message: "Generic database error.",
    retryable: false,
    details: {
      database_state: state,
      diagnostic_log_path: "C:/Studio/logs/studio-dev.log",
      migration_help_command: "& 'C:/Studio/zeekagent-migrate.exe' --help",
    },
  }));
  const message = screen.getByRole("alert").textContent;
  expect(message).toContain(title);
  expect(message).not.toContain("Generic database error.");
  expect(screen.getByText("C:/Studio/logs/studio-dev.log")).toBeTruthy();
  expect(screen.getByText("This command only shows help. It does not migrate your data.")).toBeTruthy();
});

it("copies the host command verbatim only in built-in mode", () => {
  const command = "& 'C:/Studio/zeekagent-migrate.exe' --help";
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  setup(new ServiceError({
    code: "sidecar_database_incompatible",
    message: "Close Studio before maintenance.",
    retryable: false,
    details: { migration_help_command: command },
  }));
  fireEvent.click(screen.getByRole("button", { name: "Copy migration help command" }));
  expect(writeText).toHaveBeenCalledWith(command);
  fireEvent.click(screen.getByRole("button", { name: "Service mode" }));
  fireEvent.click(screen.getByRole("option", { name: "External service" }));
  expect(screen.queryByText(command)).toBeNull();
  expect(screen.queryByRole("button", { name: "Copy migration help command" })).toBeNull();
});

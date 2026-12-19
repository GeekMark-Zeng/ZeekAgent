// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ContextPanel } from "../../apps/studio/src/features/conversation/ContextPanel";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { ServiceError } from "../../packages/client-sdk/protocol";

afterEach(() => {
  cleanup();
  localStorage.clear();
});
function setup() {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext({ connected: false });
  client.api.set(
    "getSessionContext",
    { path: { session_id: "s" } },
    { version: 7 },
  );
  client.api.set(
    "getSessionContextWindow",
    { path: { session_id: "s" } },
    {
      status: "ready",
      context_version: 8,
      estimated_input_tokens: 1234,
      model_ref: "main-model",
    },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ContextPanel sessionId="s" invocationId="child" />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return client;
}
it("uses the observed revision for mutations even when reading a child output", () => {
  const client = setup();
  expect(screen.getByText("main-model")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Clear context" }));
  expect(client.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "clearContext",
      initial: { expected_context_version: 7 },
      options: expect.objectContaining({ path: { session_id: "s" } }),
    }),
  );
});
it("disables mutations when the observed revision is unavailable", () => {
  const client = setup();
  act(() =>
    client.api.set("getSessionContext", { path: { session_id: "s" } }, {}),
  );
  expect(
    (screen.getByRole("button", { name: "Clear context" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(
    (
      screen.getByRole("button", {
        name: "Preview compression",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
});
it("shows a retry without presenting a stale window as current", () => {
  const client = setup();
  const snapshot = client.api.snapshot;
  const errorState = {
    loaded: true,
    loading: false,
    error: new ServiceError({
      code: "unavailable",
      message: "Unavailable",
      retryable: true,
    }),
    data: { status: "ready", estimated_input_tokens: 99999 },
  };
  vi.spyOn(client.api, "snapshot").mockImplementation((key) =>
    key.startsWith("getSessionContextWindow:") ? errorState : snapshot(key),
  );
  act(() =>
    client.api.set("getSessionContext", { path: { session_id: "s" } }, {}),
  );
  expect(screen.getByRole("alert").textContent).toContain(
    "Unable to load the session window.",
  );
  expect(screen.queryByText("99,999")).toBeNull();
  expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
});

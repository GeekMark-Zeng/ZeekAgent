// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  ContextStatus,
  type ContextStatusView,
} from "../../apps/studio/src/features/conversation/ContextStatus";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { status: "ready", estimated_input_tokens: 9000 },
  });
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup(cached: boolean) {
  const client = clientContext();
  if (cached)
    client.api.set(
      "getSessionContextWindow",
      { path: { session_id: "s1" } },
      { status: "ready", estimated_input_tokens: 20 },
    );
  const view: ContextStatusView = {
    endpoint: client.endpoint,
    sessionId: "s1",
    invocationId: "main-1",
    runId: "run-1",
    runStatus: "running",
    invocationStatus: "running",
    agentName: "ZeekAgent",
    isMain: true,
  };
  const content = (current = view) => (
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ContextStatus view={current} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  return { ...render(content()), content, view };
}

it("refreshes a cached window when returning after an unobserved task", async () => {
  setup(true);
  await screen.findByRole("button", {
    name: "Session context window: 9000 tokens",
  });
  expect(bridge.request).toHaveBeenCalledTimes(1);
});

it("does not duplicate the first uncached context request", async () => {
  setup(false);
  await screen.findByRole("button", {
    name: "Session context window: 9000 tokens",
  });
  await waitFor(() => expect(bridge.request).toHaveBeenCalledTimes(1));
});

it("revalidates the window when the observed task finishes without a new message event", async () => {
  const page = setup(false);
  await screen.findByRole("button", {
    name: "Session context window: 9000 tokens",
  });
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { status: "ready", estimated_input_tokens: 12000 },
  });
  page.rerender(page.content({ ...page.view, runStatus: "succeeded" }));
  await screen.findByRole("button", {
    name: "Session context window: 12000 tokens",
  });
  expect(bridge.request).toHaveBeenCalledTimes(2);
});

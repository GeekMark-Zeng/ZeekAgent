// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationTranscript } from "../src/features/conversation/ConversationTranscript";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

it("shows blocked durable task state instead of a running invocation spinner", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationTranscript
          messages={[]}
          run={{ id: "r1", status: "running" }}
          invocations={[
            {
              id: "i1",
              kind: "subagent",
              status: "running",
              agent_ref: "developer",
            },
          ]}
          tasks={[{ id: "t1", invocation_id: "i1", status: "blocked" }]}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "Open agent output: developer" }),
  );
  expect(screen.getByText("Blocked")).toBeTruthy();
  expect(screen.queryByText("Running")).toBeNull();
});

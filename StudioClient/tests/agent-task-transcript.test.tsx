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

it.each([
  { invocation: "failed", parent: "running", stream: "live", label: "Failed" },
  {
    invocation: "running",
    parent: "paused",
    stream: "live",
    label: "Run paused",
  },
  {
    invocation: "waiting_input",
    parent: "running",
    stream: "live",
    label: "Waiting for input",
  },
  {
    invocation: "running",
    parent: "running",
    stream: "disconnected",
    label: "Run updates unavailable",
  },
])(
  "does not animate stale task state for $invocation / $parent / $stream",
  ({ invocation, parent, stream, label }) => {
    localStorage.setItem(
      "zeek-studio-appearance",
      JSON.stringify({ language: "en" }),
    );
    const { container } = render(
      <PreferencesProvider>
        <ClientTestContext value={clientContext()}>
          <ConversationTranscript
            messages={[]}
            run={{ id: "r1", status: parent }}
            streamState={stream}
            invocations={[
              {
                id: "i1",
                run_id: "r1",
                kind: "subagent",
                status: invocation,
                agent_ref: "task:t1",
                title: "Implement controls",
              },
            ]}
            tasks={[{ id: "t1", invocation_id: "i1", status: "running" }]}
          />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Open agent output: Implement controls" }),
    );
    expect(screen.getByText(label)).toBeTruthy();
    expect(container.querySelector(".agent-spinner")).toBeNull();
  },
);

it.each([
  { result: {}, label: "Blocked" },
  { result: { service_shutdown: true }, label: "Execution interrupted" },
  {
    result: { service_shutdown: true, constraint_suspended: true },
    label: "Blocked",
  },
])(
  "shows $label instead of a running invocation spinner",
  ({ result, label }) => {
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
                agent_ref: "task:t1",
                title: "Implement controls",
              },
            ]}
            tasks={[
              { id: "t1", invocation_id: "i1", status: "blocked", result },
            ]}
          />
        </ClientTestContext>
      </PreferencesProvider>,
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Open agent output: Implement controls" }),
    );
    expect(screen.getByText(label)).toBeTruthy();
    expect(screen.queryByText("Running")).toBeNull();
  },
);

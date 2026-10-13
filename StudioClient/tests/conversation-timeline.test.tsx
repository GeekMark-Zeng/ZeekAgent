// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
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

it("keeps completed runtime with its turn without loading planning artifacts", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const firstRun = {
    id: "first",
    turn_id: "first-turn",
    status: "succeeded",
    elapsed_ms: 65000,
    generation: 1,
    created_at: "2026-10-10T12:00:00Z",
    phases: [{ phase: "execute", status: "completed", generation: 1 }],
  };
  const buildRun = {
    id: "build",
    turn_id: "build-turn",
    status: "running",
    generation: 1,
  };
  bridge.request.mockImplementation(async (operation, options) => ({
    status: 200,
    headers: {},
    data: {
      items:
        operation === "listTurnRuns"
          ? [options.path.turn_id === "first-turn" ? firstRun : buildRun]
          : [],
    },
  }));
  const messages = [
    {
      id: "first-answer",
      created_at: "2026-10-10T12:01:00Z",
      turn_id: "first-turn",
      role: "assistant",
      content_blocks: [{ type: "text", text: "Initial work is complete." }],
    },
    {
      id: "build-answer",
      created_at: "2026-10-10T12:02:00Z",
      turn_id: "build-turn",
      role: "assistant",
      content_blocks: [{ type: "text", text: "Writing the game." }],
    },
  ];
  const view = (key: string) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationTranscript
          key={key}
          messages={messages}
          invocations={[]}
          run={buildRun}
          session={{ id: "s1", active_run_id: "build" }}
          onRun={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const { rerender } = render(view("first"));
  const assertOrder = async () => {
    const summary = await screen.findByLabelText("Completed runtime");
    const build = screen.getByText("Writing the game.");
    expect(
      screen
        .getByText("Initial work is complete.")
        .compareDocumentPosition(summary) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(summary.textContent).toContain("1m 05s");
    expect(
      summary.compareDocumentPosition(build) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      bridge.request.mock.calls.some(
        ([operation]) => operation === "listRunOperations",
      ),
    ).toBe(false);
  };
  await assertOrder();
  rerender(view("reload"));
  await assertOrder();
});

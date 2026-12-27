// @vitest-environment jsdom
import { useState, type ReactNode } from "react";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationPage } from "../../apps/studio/src/features/conversation/ConversationPage";
import { ActionDialog } from "../../apps/studio/src/features/shared/ActionDialog";
import type { ActionDialog as Action } from "../../apps/studio/src/state/client-context";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), subscribe: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({ panels }: { panels: { conversation: ReactNode; checkpoints: ReactNode } }) =>
    <>{panels.conversation}{panels.checkpoints}</>,
}));

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

const checkpoint = {
  thread_id: "first-thread", checkpoint_ns: "", checkpoint_id: "saved", graph_version: "graph",
  config_digest: "sha256:" + "a".repeat(64),
};

function mount(reopened = false) {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext({ selectedSessionId: "s" });
  const session = { id: "s", version: 4, active_run_id: null, workspace_id: "w" };
  const run = (id: string) => ({
    id, status: "succeeded", session_id: "s", turn_id: "turn-" + id, generation: 1, version: 8,
  });
  const replies = ["Original answer", "Replayed answer"].map((text, i) => ({
    id: "answer-" + i, role: "assistant", status: "completed", turn_id: i ? "turn-second" : "turn-first",
    content_blocks: [{ type: "text", text }],
  }));
  let accepted = reopened;
  const snapshot = (id: string) => ({
    run: run(id), snapshot_cursor: "cursor-" + id, snapshot_version: 14,
    messages: replies.slice(0, id === "first" ? 1 : 2), inputs: [], questions: [], approvals: [], invocations: [],
  });
  bridge.subscribe.mockImplementation(() => () => {});
  bridge.request.mockImplementation(async (op, options = {}) => {
    const path = options.path ?? {};
    const current = accepted ? "second" : "first";
    let data: unknown = { items: [] };
    if (op === "getSession") data = session;
    if (op === "getWorkspaceAvailability") data = { status: "available" };
    if (op === "listTurns") data = { items: [{ id: "turn-" + current, effective_run_id: current }] };
    if (op === "getRun") data = run(path.run_id);
    if (op === "getRunSnapshot") data = snapshot(path.run_id);
    if (op === "listSessionRuns") data = { items: accepted ? [run("first"), run("second")] : [run("first")] };
    if (op === "listCheckpoints") data = { items: [{
      checkpoint_ref: checkpoint, source_run_id: "first", recoverable: true, generation: 1,
      superstep: 2, turn_number: 1, saved_at: "2026-12-15T14:03:12Z", task_excerpt: "Check the records.",
    }] };
    if (op === "previewResume") data = {
      source_run_id: "first", session_id: "s", source_version: 8, checkpoint_generation: 1,
      checkpoint_ref: checkpoint, preview_id: "review", impact_digest: "sha256:" + "b".repeat(64),
      expires_at: new Date(Date.now() + 60000).toISOString(), comparison_kind: "run_baseline",
      side_effects: [], changed_paths: ["note.txt"], warnings: ["Review external effects."],
    };
    if (op === "resumeRun") {
      accepted = true;
      data = { run_id: "second", turn_id: "turn-second", version: 1, generation: 1, status: "queued" };
    }
    return { data, status: op === "resumeRun" ? 202 : 200, headers: {} };
  });
  if (reopened) {
    context.api.set("getSession", { path: { session_id: "s" } }, session);
    context.api.acceptSessionStart({ session: { ...session, version: 1 }, run: { run_id: "first" } });
  }
  function View() {
    const [dialog, open] = useState<Action | null>(null);
    return <PreferencesProvider>
      <ClientTestContext value={{ ...context, dialog, openAction: open, closeDialog: () => open(null) }}>
        <ConversationPage />
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>;
  }
  render(<View />);
}

async function preview() {
  mount();
  await screen.findByText("Original answer");
  fireEvent.click(await screen.findByRole("button", { name: "Preview recovery" }));
  fireEvent.click(await screen.findByRole("button", { name: "Review replay" }));
  return within(await screen.findByRole("dialog"));
}

it("confirms a replay against its reviewed scope without editable payloads", async () => {
  const dialog = await preview();
  expect(dialog.queryAllByRole("textbox")).toHaveLength(0);
  expect(dialog.getByText("Task 1 · Step 2")).toBeTruthy();
  expect(dialog.getByText("Review external effects.")).toBeTruthy();
  expect(dialog.getByRole("button", { name: "Start replay" })).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => op === "resumeRun")).toBe(false);
});

it("stops an expired preview at final confirmation without submitting a replay", async () => {
  const dialog = await preview();
  const expired = Date.now() + 61000;
  const now = vi.spyOn(Date, "now").mockReturnValue(expired);
  try {
    fireEvent.click(dialog.getByRole("button", { name: "Start replay" }));
  } finally {
    now.mockRestore();
  }
  expect((await dialog.findByRole("alert")).textContent).toMatch(/expired/);
  expect(bridge.request.mock.calls.some(([op]) => op === "resumeRun")).toBe(false);
});

it("switches to the accepted replay even when no session read observes an active run", async () => {
  const dialog = await preview();
  fireEvent.click(dialog.getByRole("button", { name: "Start replay" }));
  await waitFor(() => expect(bridge.request.mock.calls.filter(([op]) => op === "resumeRun")).toHaveLength(1));
  expect(await screen.findByText("Replayed answer")).toBeTruthy();
  expect(screen.getByText("Original answer")).toBeTruthy();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("button", { name: "Review replay" })).toBeNull();
});

it("reopens the latest completed turn after a replay instead of using the new-session receipt", async () => {
  mount(true);
  expect(await screen.findByText("Replayed answer")).toBeTruthy();
});

// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

it("adds a published result live and displays its session-owned image", async () => {
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL() { return "blob:retained-image"; }
    static revokeObjectURL() {}
  });
  const timestamp = "2026-12-09T08:00:00Z";
  const source = { kind: "message", id: "ledger-result", session_id: "ledger-session",
    version: 2, digest: "sha256:ledger-result" };
  const reply = "The four ledger totals match.";
  const responses: Record<string, unknown> = {
    getHyperAgent: { database_epoch: "activity-db", enabled: true, dispatch_enabled: true },
    listHyperConversations: { items: [{ id: "chat", title: "Check the totals", latest_objective_id: "goal" }] },
    getHyperConversation: { id: "chat", title: "Check the totals", objective_count: 1 },
    getHyperObjective: { id: "goal", conversation_id: "chat", title: "Check the totals", intent: "active" },
    listHyperNotifications: { items: [] },
    getMessage: { id: source.id, session_id: source.session_id, role: "assistant", status: "completed",
      version: source.version, content_digest: source.digest, content_blocks: [{ type: "text", text:
        reply + "\n\n![Ledger](/api/v1/artifacts/ledger-chart/content)\n![Foreign](/api/v1/artifacts/private-chart/content)" }] },
  };
  bridge.request.mockImplementation(async (op, args) => {
    const id = args?.path?.artifact_id;
    if (op === "getArtifact") return { status: 200, headers: {}, data: {
      id, filename: id + ".png", status: "ready", media_type: "image/png",
      origin: { session_id: id === "ledger-chart" ? source.session_id : "another-session" },
    } };
    if (op === "getArtifactContent") return { status: 200, headers: {}, body_base64: "iVBORw0KGgo=" };
    return { status: 200, headers: {}, data: responses[op] ?? { items: [] } };
  });
  const client = clientContext();
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={client}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Check the totals" }));
  const chat = within(await screen.findByRole("log"));
  expect(chat.queryByText(reply)).toBeNull();
  responses.listHyperNotifications = { items: [{ id: "ledger-event", objective_id: "goal", purpose: "stage",
    state: "recorded", published_at: timestamp, stage_previews: [source] }] };
  act(() => client.api.refresh("listHyperNotifications", { conversation_id: "chat" }));
  expect(await chat.findByText(reply)).toBeTruthy();
  expect((await chat.findByRole("img", { name: "ledger-chart.png" })).getAttribute("src")).toBe("blob:retained-image");
  expect(bridge.request).not.toHaveBeenCalledWith("getArtifactContent",
    expect.objectContaining({ path: { artifact_id: "private-chart" } }));
});

it("pairs each dispatch with its own brief reply and links to that original answer", async () => {
  const timestamp = "2026-12-09T08:00:00Z";
  const task = {
    id: "task-inventory", objective_id: "goal", workspace_id: "ledger", workspace_name: "Ledger",
    outcome: "Check the opening balance", state: "dispatched", activity: "execution_finished",
    session_id: "session-ledger", run_id: "run-ledger", updated_at: timestamp,
    execution: { generation: 1, run_status: "succeeded", delivery: {
      message_id: "result", message_version: 2, message_digest: "sha256:conclusion",
    } },
  };
  const conclusion = "The opening balance matches the audit log.";
  const instruction = task.outcome;
  const steer = "Include the branch totals in the same check.";
  const followUp = "Also record which version of the ledger was checked.";
  const firstSummary = "The amount matched the audit log.";
  const secondSummary = "Checked the ledger against its November snapshot.";
  const firstReply = { run_id: "run-first", generation: 1, message_id: "first-result", message_version: 1,
    message_digest: "sha256:first", replied_at: "2026-12-09T08:03:00Z",
    excerpt: firstSummary + " The next table contains `a part\u2026" };
  const secondReply = { run_id: task.run_id, generation: 1, ...task.execution.delivery,
    replied_at: "2026-12-09T08:07:00Z", summary: "[" + secondSummary + "](https://example.com/log)",
    excerpt: "The complete second reply includes a private log excerpt." };
  const responses: Record<string, unknown> = {
    getHyperAgent: { database_epoch: "activity-db", enabled: true, dispatch_enabled: true },
    listHyperConversations: { items: [{ id: "chat", title: "Inventory", latest_objective_id: "goal" }] },
    getHyperConversation: { id: "chat", title: "Inventory", status: "active", objective_count: 2 },
    getHyperObjective: { id: "goal", conversation_id: "chat", title: "Review invoices", intent: "active",
      work_item_count: 1, input_revision: 1, planning: { status: "proposed", input_revision: 1 } },
    listHyperConversationTurns: { items: [
      { id: "hturn_earlier", objective_id: "earlier", status: "reply", text: "Hello", reply: "How can I help?" },
      { id: "hturn_check", objective_id: "goal", status: "delegated", text: "Please check the accounts." },
    ] },
    listHyperNotifications: { items: [{ id: "result-notice", objective_id: "goal", purpose: "workspace_report",
      state: "recorded", published_at: timestamp, source: { kind: "workspace_report", report_kind: "result",
        label: conclusion, workspace_name: "Ledger", session_id: "session-ledger", workspace_id: "ledger" } }] },
    listHyperTasks: { items: [task] },
    getHyperTask: task,
    listHyperTaskInstructions: { items: [
      { id: "follow-up", turn_id: "turn-follow-up", source_excerpt: followUp,
        text: "Apply the accompanying user request to this work item.",
        delivered_at: "2026-12-09T08:05:00Z", reply: secondReply },
      { id: "steer", turn_id: "turn-first", text: steer,
        delivered_at: "2026-12-09T08:02:00Z", reply: firstReply },
      { id: "instruction", turn_id: "turn-first", text: instruction, delivered_at: timestamp, reply: firstReply },
    ] },
    getMessage: { id: "result", status: "completed", role: "assistant", session_id: "session-ledger",
      version: 2, content_digest: "sha256:conclusion", content_blocks: [{ type: "text", text: secondReply.excerpt }] },
  };
  bridge.request.mockImplementation(async op => ({ status: 200, headers: {}, data: responses[op] ?? { items: [] } }));
  const client = clientContext();
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={client}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Inventory" }));
  const chat = within(await screen.findByRole("log"));
  expect(await chat.findByText(conclusion)).toBeTruthy();
  expect(chat.getByText("How can I help?")).toBeTruthy();
  expect(chat.queryByText("Workspace results")).toBeNull();
  expect(chat.queryByRole("button", { name: /open workspace conversation/i })).toBeNull();

  const activity = within(screen.getByRole("complementary", { name: "Activity" }));
  fireEvent.click(await activity.findByRole("button", { name: /Check the opening balance/ }));
  expect(await activity.findByRole("button", { name: "Open workspace conversation" })).toBeTruthy();
  const timeline = within(await activity.findByRole("list", { name: "Assignment timeline" }));
  await timeline.findByText(secondSummary);
  const entries = timeline.getAllByRole("listitem");
  expect(entries).toHaveLength(5);
  const [firstInstruction, steeringInstruction, firstAnswer, secondInstruction, secondAnswer] = entries;
  expect(within(firstInstruction).getByText(instruction)).toBeTruthy();
  expect(activity.getAllByText(instruction)).toHaveLength(1);
  expect(within(steeringInstruction).getByText(steer)).toBeTruthy();
  expect(within(firstAnswer).getByText(firstSummary)).toBeTruthy();
  expect(firstAnswer.textContent).not.toContain("a part");
  expect(within(secondInstruction).getByText(followUp)).toBeTruthy();
  expect(timeline.queryByText(/accompanying user request/)).toBeNull();
  expect(within(secondAnswer).getByText(secondSummary)).toBeTruthy();
  expect(activity.queryByText(secondReply.excerpt)).toBeNull();
  expect(chat.queryByText(instruction)).toBeNull();
  expect(bridge.request).not.toHaveBeenCalledWith("getMessage", expect.anything());
  fireEvent.click(within(firstAnswer).getByRole("button", { name: "Open original reply" }));
  expect(client.selectSession).toHaveBeenCalledWith(task.session_id, {
    kind: "message", id: firstReply.message_id, version: 1, digest: firstReply.message_digest,
    runId: firstReply.run_id, generation: 1,
  });
});

it("finds pending tasks beyond the first activity page and removes them once resolved", async () => {
  const responses: Record<string, unknown> = {
    getHyperAgent: { database_epoch: "activity-db", enabled: true, dispatch_enabled: true },
    listHyperConversations: { items: [{ id: "chat", title: "Triage" }] },
    getHyperConversation: { id: "chat", title: "Triage", status: "active", objective_count: 2 },
  };
  const pending = { id: "older", activity: "waiting_approval", outcome: "Review ledger" };
  let resolved = false;
  bridge.request.mockImplementation(async (op, args) => {
    let data = responses[op] ?? { items: [] };
    if (op === "listHyperTasks") {
      if (args.query?.needs_input) {
        data = resolved ? { items: [] } : args.query.cursor ? { items: [pending] } :
          { items: [{ ...pending, id: "newer", outcome: "Review invoice" }], next_cursor: "pending" };
      } else data = { items: [{ id: "latest", activity: "execution_finished", outcome: "Closed" }],
        next_cursor: "more" };
    }
    return { status: 200, headers: {}, data };
  });
  const client = clientContext();
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={client}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Triage" }));
  const activity = within(await screen.findByRole("complementary", { name: "Activity" }));
  await activity.findByText("Closed");
  fireEvent.click(activity.getByRole("button", { name: "Needs input" }));
  await activity.findByText("Review invoice");
  fireEvent.click(activity.getByRole("button", { name: "Load more activity" }));
  await activity.findByText("Review ledger");
  resolved = true;
  act(() => client.api.refresh("listHyperTasks", { conversation_id: "chat" }));
  expect(await activity.findByText("Nothing needs your input.")).toBeTruthy();
  expect(activity.queryByText("Review ledger")).toBeNull();
  fireEvent.click(activity.getByRole("button", { name: "Needs input" }));
  expect(await activity.findByText("Closed")).toBeTruthy();
});

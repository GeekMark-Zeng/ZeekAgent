// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationMessages } from "../../apps/studio/src/features/hyperagent/ConversationMessages";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
const ok = (data: unknown) => ({ status: 200, headers: {}, data });
const objective = "dispatch";
const at = (second: number) => `2026-12-27T10:00:0${second}Z`;

function event(id: string, kind: "progress" | "result" | "needs_decision", label: string, second: number) {
  const source = {
    id, kind: "workspace_report", version: 1, digest: "hash-" + id,
    ...(kind !== "progress" && { report_kind: kind }),
    task_id: "job", workspace_id: "studio", workspace_name: "Studio", session_id: "session",
    run_id: "run", generation: 1, label,
  };
  return {
    id: "notice_" + id, purpose: kind === "progress" ? "stage" : "workspace_report",
    subject_id: id, state: kind === "needs_decision" ? "pending" : "recorded",
    published_at: at(second), objective_id: objective, semantic_revision: 1,
    source_count: 1, source, stage_previews: [source],
  };
}
const progress = event("progress", "progress", "Built the import screen.", 1);
const decision = event("decision", "needs_decision", "Which backup should I use?", 2);
const result = event("result", "result", "Import paused at the missing backup.", 3);
type Notice = ReturnType<typeof event>;
function mount(rows: Notice[], latest = rows[0], show = true) {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext();
  const quote = vi.fn();
  bridge.request.mockImplementation(async op => {
    if (op === "getHyperNotificationPreferences") return ok({ database_epoch: "db", progress_in_conversation: show });
    if (op === "getHyperLatestProgressReport") return ok({ objective_id: objective, report: {
      ...latest.source, kind: latest.source.report_kind ?? "progress", created_at: latest.published_at,
      excerpt: latest.source.label,
    } });
    if (op === "listHyperNotifications") return ok({ items: rows });
    if (op === "markHyperConversationRead") return { status: 204, headers: {}, data: null };
    return ok({ items: [] });
  });
  const view = (jump?: string, unread = [] as { objective_id: string; message_id: string; revision: number; token: string }[]) =>
    <PreferencesProvider><ClientTestContext value={client}>
      <ConversationMessages objective={objective} conversation="chat" epoch="db" sent={0} live onQuote={quote}
        detail={{ id: objective, closure: "completed" }} unread={unread}
        quoteJump={jump ? { message_id: jump, excerpt: "Earlier message", objective_id: objective, source_task_id: "job" } : undefined} />
    </ClientTestContext></PreferencesProvider>;
  const { rerender } = render(view());
  return { log: within(screen.getByRole("log")), client, quote, jump: (id: string) => rerender(view(id)),
    read: (row: Notice) => rerender(view(undefined, [{ message_id: row.id, revision: row.semantic_revision,
      objective_id: objective, token: "token-" + row.id }])) };
}
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.resetAllMocks();
});

it("keeps a staged update, a pending decision and a final report exactly once after completion", async () => {
  const { log, client } = mount([result, decision, progress]);
  await log.findByText(result.source.label);
  await waitFor(() => expect(bridge.request.mock.calls.some(([op]) => op === "getHyperLatestProgressReport")).toBe(true));
  expect(log.getAllByText(result.source.label)).toHaveLength(1);
  expect(log.queryByText("Latest workspace progress")).toBeNull();
  expect(log.getByText(progress.source.label)).toBeTruthy();
  expect(log.getByText("Decision requested")).toBeTruthy();
  const asking = log.getByText(decision.source.label).closest<HTMLElement>(".message.assistant")!;
  fireEvent.click(within(asking).getByRole("button", { name: "Open workspace conversation · Studio" }));
  expect(client.selectSession).toHaveBeenCalledWith("session", undefined);
  expect(log.queryByText("Awaiting acceptance")).toBeNull();
});

it("reads the pending decision only once its actual message is visible and supports quoting it", async () => {
  vi.spyOn(document, "hasFocus").mockReturnValue(true);
  const { log, quote, read } = mount([decision], decision, false);
  read(decision);
  const content = await log.findByText(decision.source.label);
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("markHyperConversationRead", expect.objectContaining({
    body: expect.objectContaining({ token: "token-notice_decision", objective_id: objective }),
  })));
  fireEvent.contextMenu(content);
  fireEvent.click(screen.getByRole("menuitem", { name: "Reply" }));
  expect(quote).toHaveBeenCalledWith(expect.objectContaining({ message_id: "notice-" + decision.id }));
});

it("keeps earlier progress alongside a new stage and routes a legacy preview quote to its durable message", async () => {
  const next = event("next", "progress", "Restored the import sample.", 2);
  const { log, jump } = mount([next, progress]);
  const old = await log.findByText(progress.source.label);
  expect(log.getAllByText(next.source.label)).toHaveLength(1);
  jump("progress-progress");
  await waitFor(() => expect(document.activeElement).toBe(old.closest(".message.assistant")));
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperTaskReports")).toBe(false);
});

it("keeps the original revision of a duplicate notice when reading and jumping to it", async () => {
  vi.spyOn(document, "hasFocus").mockReturnValue(true);
  const duplicate = { ...result, id: "notice_previous", semantic_revision: 2 };
  const { log, jump, read } = mount([result, duplicate]);
  const current = await log.findByText(result.source.label);
  jump("notice-notice_previous");
  await waitFor(() => expect(document.activeElement).toBe(current.closest(".message.assistant")));
  read(duplicate);
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("markHyperConversationRead", expect.objectContaining({
    body: expect.objectContaining({ token: "token-notice_previous", objective_id: objective }),
  })));
  expect(log.getAllByText(result.source.label)).toHaveLength(1);
});

it("retains the order of distinct reports issued in a single transaction", async () => {
  const reports = [result, decision, progress].map(row => ({ ...row, published_at: at(3) }));
  const { log } = mount(reports);
  await log.findByText(progress.source.label);
  const transcript = screen.getByRole("log").textContent!;
  expect(transcript.indexOf(progress.source.label)).toBeLessThan(transcript.indexOf(decision.source.label));
  expect(transcript.indexOf(decision.source.label)).toBeLessThan(transcript.indexOf(result.source.label));
});

it("loads older notification history when an unread marker uses a native report notice ID", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "listHyperNotifications") return ok(options.query.cursor === "older"
      ? { items: [decision] } : { items: [result], next_cursor: "older" });
    return ok({ items: [] });
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ConversationMessages objective={objective} conversation="chat" epoch="db" sent={0}
      unreadJump={{ message_id: decision.id }} />
  </ClientTestContext></PreferencesProvider>);
  const target = await screen.findByText(decision.source.label);
  await waitFor(() => expect(document.activeElement).toBe(target.closest(".message.assistant")));
});

it("does not expose silent stage updates when progress is disabled or erase distinct reports with equal prose", async () => {
  const first = event("first", "result", result.source.label, 2);
  const { log } = mount([result, first, progress], result, false);
  await waitFor(() => expect(log.getAllByText(result.source.label)).toHaveLength(2));
  expect(log.queryByText(progress.source.label)).toBeNull();
});

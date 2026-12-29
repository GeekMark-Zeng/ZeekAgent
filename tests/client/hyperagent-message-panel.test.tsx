// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationTurn } from "../../apps/studio/src/features/hyperagent/ConversationTurn";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { ObjectiveConversation } from "../../apps/studio/src/features/hyperagent/ObjectiveConversation";
import { ConversationMessages } from "../../apps/studio/src/features/hyperagent/ConversationMessages";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
const ok = (data: unknown) => ({ status: 200, headers: {}, data });

it("keeps a settled negative decision in its own conversation without an acceptance report", async () => {
  bridge.request.mockResolvedValue(ok({ items: [] }));
  const objective = { id: "release", synthesis: { status: "blocked", reason: "workspace_acceptance_incomplete",
    assessment_digest: "sha256:current" } };
  const history = (id: string) => <ConversationMessages objective={id} epoch="db" sent={0} detail={objective} />;
  const view = mount(history("release"));
  const log = within(screen.getByRole("log"));
  expect(await log.findByText("Delivery did not pass acceptance")).toBeTruthy();
  expect(log.queryByRole("button", { name: "View acceptance report" })).toBeNull();
  view(history("another"));
  expect(log.queryByText("Delivery did not pass acceptance")).toBeNull();
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function mount(content: ReactNode, context = clientContext()) {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const wrap = (view: ReactNode) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>{view}</ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(wrap(content));
  return (next: ReactNode) => view.rerender(wrap(next));
}

it("dates both sides of consecutive exchanges and keeps group dividers separate from the bubble actions", async () => {
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperConversationTurns" ? [
    { id: "third", status: "reply", text: "Third question", reply: "Third answer",
      created_at: "2026-12-06T12:00:00Z", responded_at: "2026-12-06T12:00:30Z" },
    { id: "second", status: "reply", text: "Second question", reply: "Second answer",
      created_at: "2026-12-05T01:04:00Z", responded_at: "2026-12-05T01:10:00Z" },
    { id: "first", status: "reply", text: "First question", reply: "First answer",
      created_at: "2026-12-05T01:00:00Z", responded_at: "2026-12-05T01:00:30Z" },
  ] : [] }));
  mount(<ConversationMessages objective="" conversation="chat" epoch="db" sent={0} />);
  const log = screen.getByRole("log");
  await within(log).findByText("Second answer");
  const timeLabels = [...log.querySelectorAll<HTMLTimeElement>(".hyper-chat-time")];
  expect(timeLabels.map(label => label.dateTime)).toEqual([
    "2026-12-05T01:00:00Z", "2026-12-05T01:10:00Z", "2026-12-06T12:00:00Z",
  ]);
  expect(log.querySelector(".message-sender, .hyper-signature")).toBeNull();
  expect([...log.querySelectorAll(".message footer time")].map(node => node.getAttribute("datetime"))).toEqual([
    "2026-12-05T01:00:00Z", "2026-12-05T01:00:30Z", "2026-12-05T01:04:00Z",
    "2026-12-05T01:10:00Z", "2026-12-06T12:00:00Z", "2026-12-06T12:00:30Z",
  ]);
  const copy = within(log).getAllByRole("button", { name: "Copy message" });
  expect(copy).toHaveLength(3);
  for (const button of copy) {
    expect(button.closest("footer")?.querySelector("time")).toBeTruthy();
    expect(button.closest(".message-content")).toBeNull();
  }
});

it("shows a new time above the next day's first bubble even after a short pause", async () => {
  const before = new Date(2026, 11, 5, 23, 58).toISOString();
  const after = new Date(2026, 11, 6, 0, 1).toISOString();
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperConversationTurns" ? [
    { id: "turn", status: "reply", text: "Late question", reply: "Early answer",
      created_at: before, responded_at: after },
  ] : [] }));
  mount(<ConversationMessages objective="" conversation="chat" epoch="db" sent={0} />);
  const answer = await screen.findByText("Early answer");
  expect(answer.closest(".message")?.previousElementSibling?.getAttribute("datetime")).toBe(after);
  expect(screen.getByRole("log").querySelector("time")?.dateTime).toBe(before);
});

it("quotes an assistant reply through the context menu and sends it separately from the text", async () => {
  bridge.request.mockImplementation(async op => {
    if (op === "createHyperObjective") return ok({ conversation_id: "chat", turn_id: "new-turn" });
    if (op === "listHyperConversationTurns") return ok({ items: [
      { id: "earlier", status: "reply", text: "How do we save it?", reply: "Use local storage." },
    ] });
    return ok({ items: [] });
  });
  mount(<ObjectiveConversation id="" conversation="chat" scope="local" epoch="db" detail={{}} canSend
    select={vi.fn()} clearFocus={vi.fn()} />);
  fireEvent.contextMenu(await screen.findByText("Use local storage."), { clientX: 160, clientY: 100 });
  fireEvent.click(screen.getByRole("menuitem", { name: "Reply" }));
  expect(within(screen.getByRole("group", { name: "Quoted message" })).getByText("Use local storage.")).toBeTruthy();
  const editor = screen.getByRole("textbox", { name: "Message HyperAgent" });
  fireEvent.change(editor, { target: { value: "Why use it?" } });
  fireEvent.submit(editor.closest("form")!);
  expect(bridge.request).toHaveBeenCalledWith("createHyperObjective", expect.objectContaining({
    body: expect.objectContaining({ text: "Why use it?",
      reply_to: { message_id: "reply-earlier", excerpt: "Use local storage." } }),
  }));
});

it("loads older history and focuses the quoted original without replacing the reply", async () => {
  bridge.request.mockImplementation(async (op, options) => {
    if (op !== "listHyperConversationTurns") return ok({ items: [] });
    return ok(options.query?.cursor ? { items: [
      { id: "original", status: "reply", text: "Original question", reply: "Original answer" },
    ] } : { items: [
      { id: "recent", status: "reply", text: "Why did you choose that?", reply: "A recent reply",
        reply_to: { message_id: "reply-original", excerpt: "Original answer" } },
    ], next_cursor: "older" });
  });
  mount(<ConversationMessages objective="" conversation="chat" epoch="db" sent={0} />);
  const log = within(screen.getByRole("log"));
  fireEvent.click(await log.findByRole("button", { name: "Jump to quoted message" }));
  const earlier = await log.findByText("Original answer", { selector: ".markdown-body p" });
  expect(document.activeElement).toBe(earlier.closest(".message.assistant"));
  expect(log.getByText("A recent reply")).toBeTruthy();
});

it("can quote a user message and remove its preview without changing the draft", async () => {
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperConversationTurns" ? [
    { id: "first", status: "reply", text: "How are we doing?", reply: "Ready." },
  ] : [] }));
  mount(<ObjectiveConversation id="" conversation="chat" scope="local" epoch="db" detail={{}} canSend
    select={vi.fn()} clearFocus={vi.fn()} />);
  const editor = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Message HyperAgent" });
  fireEvent.change(editor, { target: { value: "Please explain." } });
  fireEvent.contextMenu(await screen.findByText("How are we doing?"));
  fireEvent.click(screen.getByRole("menuitem", { name: "Reply" }));
  const quote = screen.getByRole("group", { name: "Quoted message" });
  expect(within(quote).getByText("How are we doing?")).toBeTruthy();
  fireEvent.click(within(quote).getByRole("button", { name: "Remove quote" }));
  expect(screen.queryByRole("group", { name: "Quoted message" })).toBeNull();
  expect(editor.value).toBe("Please explain.");
});

it("opens an earlier workspace progress reply from its original report after the objective ends", async () => {
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "listHyperConversationTurns") return ok({ items: [{ id: "later", status: "reply",
      text: "Was the opening balance checked?", reply: "Yes.", created_at: "2026-12-05T02:00:00Z",
      reply_to: { message_id: "progress-original", excerpt: "Opening balance checked.", objective_id: "goal",
        source_task_id: "ledger-check" } }] });
    if (op === "listHyperTaskReports") {
      expect(options.path).toEqual({ task_id: "ledger-check" });
      expect(options.query).toEqual({ objective_id: "goal", report_id: "original", limit: 1 });
      return ok({ items: [{ id: "original", summary: "Opening balance checked.", kind: "progress",
        workspace_name: "Ledger", workspace_id: "ledger", session_id: "ledger-session",
        created_at: "2026-12-05T01:00:00Z" }] });
    }
    return ok({ items: [] });
  });
  const context = clientContext();
  mount(<ConversationMessages objective="goal" conversation="chat" epoch="db" sent={0}
    detail={{ id: "goal", closure: "completed" }} />, context);
  const log = within(screen.getByRole("log"));
  fireEvent.click(await log.findByRole("button", { name: "Jump to quoted message" }));
  const original = await log.findByText("Opening balance checked.", { selector: ".markdown-body p" });
  expect(document.activeElement).toBe(original.closest(".message.assistant"));
  fireEvent.click(log.getByRole("button", { name: "Open workspace conversation · Ledger" }));
  expect(context.selectSession).toHaveBeenCalledWith("ledger-session", undefined);
});

it("opens the original milestone in another objective of the same chat", async () => {
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "db"]), "active");
  const context = clientContext();
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "db" });
    if (op === "getHyperObjective") {
      const id = options.path.objective_id;
      return ok({ id, title: `Objective ${id}`, conversation_id: "chat", intent: "active" });
    }
    if (op === "getHyperConversation") return ok({ id: "chat", title: "Release chat", objective_count: 2 });
    if (op === "listHyperConversationTurns" && options.path.conversation_id === "chat") {
      return ok({ items: [{ id: "followup", status: "reply", text: "What was the first result?", reply: "Ready.",
        reply_to: { message_id: "notice-shipped", excerpt: "The prototype is ready.", objective_id: "original" } }] });
    }
    if (op === "listHyperNotifications" && options.query.conversation_id === "chat" && !options.query.pending_only) {
      return ok({ items: [{ id: "shipped", objective_id: "original", purpose: "workspace_report", state: "recorded",
        source: { id: "report", kind: "workspace_report", report_kind: "result", workspace_name: "Web",
          label: "The prototype is ready." } }] });
    }
    return ok({ items: [] });
  });
  mount(<HyperAgentPage />, context);
  fireEvent.click(await screen.findByRole("button", { name: "Jump to quoted message" }));
  const original = await within(screen.getByRole("log")).findByText("The prototype is ready.", {
    selector: ".message.assistant .markdown-body p",
  });
  expect(document.activeElement).toBe(original.closest(".message.assistant"));
  expect(context.notice).not.toHaveBeenCalledWith("Quoted message is unavailable in this conversation.");
});

it("inserts older conversation turns above the current messages", async () => {
  bridge.request.mockImplementation(async (op, options) => {
    if (op !== "listHyperConversationTurns") return ok({ items: [] });
    const older = !!options.query?.cursor;
    return ok({
      items: [{ id: older ? "older" : "recent", status: "reply",
        text: older ? "Older question" : "Recent question", reply: older ? "Older answer" : "Recent answer",
        created_at: older ? "2026-12-05T01:00:00Z" : "2026-12-05T02:00:00Z" }],
      ...(older ? {} : { next_cursor: "older-turn", snapshot_cursor: "history" }),
    });
  });
  mount(<ConversationMessages objective="" conversation="chat" epoch="db" sent={0} />);
  const log = within(screen.getByRole("log"));
  const recent = await log.findByText("Recent answer");
  fireEvent.click(log.getByRole("button", { name: "Load older messages" }));
  const older = await log.findByText("Older answer");
  expect(log.getByText("Recent answer")).toBe(recent);
  expect(older.compareDocumentPosition(recent) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(log.queryByRole("button", { name: "Next page" })).toBeNull();
});

it("shows verified phase facts as chat bubbles before a final result exists", async () => {
  const updates = ["checking", "rechecking", "repairing"].map((milestone, index) => ({
    id: "phase-" + index, objective_id: "release", purpose: "milestone", state: "recorded",
    published_at: "2026-12-05T02:0" + index + ":00Z",
    source: { id: "phase", kind: "run", milestone, count: index + 1, workspace_name: "Web",
      workspace_id: "web", session_id: "workspace-chat", label: "private detail" },
  }));
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? updates : [] }));
  mount(<ConversationMessages objective="release" epoch="db" sent={0} detail={{ id: "release" }} />);
  const log = within(screen.getByRole("log"));
  expect((await log.findByText("One file changed. I'm checking the work against your requirements."))
    .closest(".message.assistant")).toBeTruthy();
  expect(log.getByText("2 checks are blocked. I'm checking them again.")).toBeTruthy();
  expect(log.getByText("The review found 3 issues. Work on the fixes has started.")).toBeTruthy();
  expect(log.getAllByRole("button", { name: "Open workspace conversation · Web" })).toHaveLength(3);
  expect(log.queryByText(/private detail/)).toBeNull();
});

it("shows a concise workspace update and opens its original conversation", async () => {
  const context = clientContext();
  const update = {
    id: "notice", objective_id: "release", purpose: "workspace_report", state: "recorded",
    published_at: "2026-12-05T02:00:00Z",
    source: { id: "report", kind: "workspace_report", report_kind: "result", workspace_name: "Web",
      workspace_id: "web", session_id: "workspace-chat",
      label: "The release is ready. " + "Technical details. ".repeat(30) },
  };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="release" epoch="db" sent={0} detail={{ id: "release" }} />, context);
  const log = within(screen.getByRole("log"));
  const excerpt = await log.findByText(/^The release is ready\./);
  expect(excerpt.textContent!.length).toBeLessThan(250);
  expect(excerpt.closest(".message.assistant")).toBeTruthy();
  fireEvent.click(log.getByRole("button", { name: "Open workspace conversation · Web" }));
  expect(context.selectWorkspace).toHaveBeenCalledWith("web");
  expect(context.selectSession).toHaveBeenCalledWith("workspace-chat", undefined);
  expect(log.queryByRole("button", { name: "Open workspace report" })).toBeNull();
});

it("keeps batched stage findings beside their corresponding workspace links without loading full transcripts", async () => {
  const previews = ["Ledger", "Restore"].map(name => ({
    kind: "message", id: name + "-result", workspace_id: name, session_id: "session-" + name,
    workspace_name: name, version: 3, digest: "sha256:" + name,
    label: name === "Ledger" ? "The invoice total changed." : "The last backup is incomplete.",
  }));
  const row = { id: "batch", objective_id: "release", purpose: "stage", state: "recorded",
    source_count: 2, stage_previews: previews, published_at: "2026-12-05T02:00:00Z" };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [row] : [] }));
  mount(<ConversationMessages objective="release" epoch="db" sent={0} detail={{ id: "release" }} />);
  const log = within(screen.getByRole("log"));
  for (const item of previews) {
    const button = await log.findByRole("button", { name: "Open workspace conversation · " + item.workspace_name });
    expect(button.closest("section")?.textContent).toContain(item.label);
  }
  expect(bridge.request.mock.calls.some(([op]) => op === "getMessage")).toBe(false);
});

it("ends a clipped batched stage preview before a partial record ID", async () => {
  const label = "The signed amounts differ.\n" + "**Ledger** ".repeat(11);
  const source = { kind: "message", workspace_name: "Data", id: "one", session_id: "a", workspace_id: "wa",
    label: label.slice(0, 155).padEnd(155) + "\n**H-" };
  const row = { id: "notice", purpose: "stage", state: "recorded", source_count: 2, objective_id: "goal",
    stage_previews: [source, { ...source, id: "two", session_id: "b", workspace_id: "wb", label: "No change." }] };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [row] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = await screen.findByText(/^The signed amounts differ/);
  expect(bubble.textContent).toBe("The signed amounts differ.");
});

it("ends a fixed-width workspace report before an unfinished filename", async () => {
  const outcome = "Creation was denied by the project policy.";
  const cut = " Please include the following in the current scope: " + "docs/".repeat(19);
  const label = (outcome + cut).slice(0, 171) + "example.t";
  expect(Array.from(label)).toHaveLength(180);
  const row = { id: "ticket", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { kind: "workspace_report", id: "note", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [row] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = await screen.findByText(/^Creation was denied/);
  expect(bubble.textContent).toBe(outcome);
});

it("keeps a clipped blocker visible even after a successful sentence", async () => {
  const label = ("The build passed. Deployment failed because the endpoint " + "cannot be reached ".repeat(9))
    .slice(0, 180);
  const row = { id: "ticket", objective_id: "goal", state: "pending", purpose: "workspace_report",
    source: { kind: "workspace_report", id: "note", report_kind: "needs_decision", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [row] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = await screen.findByText(/Deployment failed/);
  expect(bubble.textContent).toMatch(/\u2026$/);
});

const delivered = {
  id: "delivered", objective_id: "rooms", state: "recorded", purpose: "final", source_count: 1,
  published_at: "2026-12-13T12:31:15Z", semantic_revision: 1,
  stage_previews: [{ id: "answer", kind: "message", version: 2, digest: "sha256:original",
    session_id: "session", workspace_id: "workspace", workspace_name: "Rooms" }],
};

it("keeps the original delegation without echoing the plan or an answered workspace choice", async () => {
  const input = { id: "source", objective_id: "rooms", text: "Build a room scheduler.",
    created_at: "2026-12-13T12:17:51Z", input_revision: 1,
    planning: { status: "proposed", summary: "Implement the scheduler", responded_at: "2026-12-13T12:18:03Z" } };
  const resolved = { id: "choice", objective_id: "rooms", purpose: "workspace_choice",
    state: "resolved", published_at: "2026-12-13T12:18:05Z", semantic_revision: 1, source: null };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperConversationTurns"
    ? [{ ...input, id: "hturn_request", input_id: input.id, status: "delegated" }]
    : op === "listHyperNotifications" ? [resolved] : [] }));
  mount(<ConversationMessages objective="rooms" conversation="chat" sent={0} epoch="db" />);
  const log = await screen.findByRole("log");
  await within(log).findByText(input.text);
  expect(log.textContent).not.toContain(input.planning.summary);
  expect(log.textContent).not.toContain("Choose a workspace");
  expect(log.querySelectorAll(".message.assistant")).toHaveLength(0);
  expect(log.querySelectorAll(".hyper-chat-time")).toHaveLength(1);
});

it("offers the only current workspace as a direct confirmation without echoing the task", async () => {
  const workspace = { id: "ws", name: "Release Docs", root_path: "/release/docs" };
  const choice = { id: "pick", objective_id: "rooms", version: 3, input_revision: 2,
    state: "needs_choice", candidates: [workspace], outcome: "Review every line of the release procedure." };
  const pending = { id: "request", objective_id: "rooms", purpose: "workspace_choice", state: "pending",
    semantic_revision: 3, source: { id: choice.id, version: choice.version, kind: "target", label: choice.outcome } };
  let attempts = 0;
  bridge.request.mockImplementation(async op => {
    if (op === "answerHyperTargetResolution") {
      if (!attempts++) throw Error("No response");
      return ok({ ...choice, state: "registered", work_item_id: "work" });
    }
    return ok({ items: op === "listHyperNotifications" ? [pending] : [] });
  });
  const open = vi.fn();
  const view = (version: number, enabled: boolean) =>
    <ConversationMessages objective="rooms" epoch="db" sent={0} revision={2} openObjective={open}
      workspaceChoices={[{ ...choice, version }]} canSelectOriginal={enabled} />;
  const renderAgain = mount(view(4, true));
  const log = within(screen.getByRole("log"));
  await log.findByText("Which workspace should I use?");
  expect(log.queryByRole("button", { name: "Confirm workspace" })).toBeNull();
  renderAgain(view(3, false));
  expect(log.queryByRole("button", { name: "Confirm workspace" })).toBeNull();
  renderAgain(view(3, true));
  const path = await log.findByText(workspace.root_path);
  const bubble = within(path.closest<HTMLElement>(".message.assistant")!);
  expect(bubble.getByText(/Release Docs/)).toBeTruthy();
  expect(bubble.queryByText(choice.outcome)).toBeNull();
  expect(bubble.queryByText("Which workspace should I use?")).toBeNull();
  fireEvent.click(bubble.getByRole("button", { name: "Workspace details" }));
  expect(open).toHaveBeenCalledWith("rooms", { kind: "target", id: "pick" });
  expect(attempts).toBe(0);
  fireEvent.click(bubble.getByRole("button", { name: "Confirm workspace" }));
  await bubble.findByText("No response");
  fireEvent.click(bubble.getByRole("button", { name: "Confirm workspace" }));
  const calls = bridge.request.mock.calls.filter(([op]) => op === "answerHyperTargetResolution");
  expect(calls).toHaveLength(2);
  expect(calls[0][1]).toEqual({
    path: { objective_id: "rooms", resolution_id: "pick" },
    headers: { "If-Match": '"3"', "Idempotency-Key": expect.any(String) },
    body: { database_epoch: "db", text: "ws" },
  });
  expect(calls[1][1]).toEqual(calls[0][1]);
  expect(bridge.request.mock.calls.some(([op]) => op.startsWith("submitHyper"))).toBe(false);
});

it("lets the user confirm one exact destination in a batch without answering the other rows", async () => {
  const choices = ["docs", "Ledger", "Archive"].map((name, i) => ({
    id: "pick-" + i, objective_id: "release", version: i + 2, input_revision: 1, state: "needs_choice",
    outcome: "Review " + name, candidates: [{ id: "ws-" + i, name, root_path: "/work/" + name }],
  }));
  const notices = choices.map((choice, i) => ({
    id: "notice-" + i, objective_id: "release", purpose: "workspace_choice", state: "pending",
    semantic_revision: i + 2,
    source: { id: choice.id, version: choice.version, kind: "target", label: choice.outcome },
  }));
  choices[2].candidates.push({ id: "other", name: "Old archive", root_path: "/work/other" });
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? notices : [] }));
  mount(<ConversationMessages objective="release" epoch="db" sent={0} revision={1} openObjective={vi.fn()}
    workspaceChoices={[...choices].reverse()} canSelectOriginal />);
  const path = await screen.findByText("/work/Ledger");
  const log = within(screen.getByRole("log"));
  expect(log.getAllByRole("button", { name: "Confirm workspace" })).toHaveLength(2);
  expect(log.getByText("Which workspace should I use?")).toBeTruthy();
  const bubble = within(path.closest<HTMLElement>(".message.assistant")!);
  expect(bubble.getByText("Review Ledger")).toBeTruthy();
  fireEvent.click(bubble.getByRole("button", { name: "Confirm workspace" }));
  const calls = bridge.request.mock.calls.filter(([op]) => op === "answerHyperTargetResolution");
  expect(calls.map(([, args]) => args)).toEqual([{
    path: { objective_id: "release", resolution_id: "pick-1" },
    headers: { "If-Match": '"3"', "Idempotency-Key": expect.any(String) },
    body: { database_epoch: "db", text: "ws-1" },
  }]);
  expect(bridge.request.mock.calls.some(([op]) => op.startsWith("submitHyper"))).toBe(false);
});

it("turns a workspace choice into one actionable question and removes it once answered", async () => {
  const open = vi.fn();
  const choice = { id: "request", objective_id: "rooms", purpose: "workspace_choice", state: "pending",
    semantic_revision: 1, source: { id: "pick", kind: "target", label: "Update the booking page" } };
  let answered = false;
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications"
    ? [answered ? { ...choice, state: "resolved", source: null } : choice] : [] }));
  const context = clientContext();
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0} openObjective={open} />, context);
  const log = within(screen.getByRole("log"));
  expect(await log.findByText("Which workspace should I use?")).toBeTruthy();
  fireEvent.click(log.getByRole("button", { name: "Choose a workspace" }));
  expect(open).toHaveBeenCalledWith("rooms", { kind: "target", id: "pick" });
  answered = true;
  context.api.refresh("listHyperNotifications", { objective_id: "rooms" });
  await log.findByText("New conversation");
  expect(log.queryByText(/Resolved/)).toBeNull();
});

const settledRooms = {
  id: "finished", objective_id: "rooms", purpose: "execution_summary", state: "recorded",
  semantic_revision: 1, published_at: "2026-12-13T12:31:15.8Z",
  execution_summary: [{ task_id: "task", workspace_id: "workspace", session_id: "session",
    workspace_name: "Rooms", status: "completed", verification_status: "completed" }],
};

const modelFailure = {
  id: "interrupted", objective_id: "rooms", purpose: "blocked", state: "pending",
  semantic_revision: 252, published_at: "2026-12-13T12:31:15.7Z",
  source: { id: "run", kind: "run", generation: 1, task_id: "task", workspace_id: "workspace",
    session_id: "session", workspace_name: "Rooms", label: "The model request failed." },
};

it("shows an unconfirmed model response in Chinese and links to the right task without retrying", async () => {
  const label = "Reconcile the model request before continuing.";
  const blocked = { ...modelFailure, source: { ...modelFailure.source, label } };
  bridge.request.mockImplementation(async op => ok({
    items: op === "listHyperNotifications" ? [blocked] : [],
  }));
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ConversationMessages objective="rooms" epoch="db" sent={0} />
  </ClientTestContext></PreferencesProvider>);
  const log = within(screen.getByRole("log"));
  await log.findByText(/\u6a21\u578b\u8bf7\u6c42\u7684\u7ed3\u679c\u5c1a\u672a\u786e\u8ba4/);
  expect(log.queryByText(label)).toBeNull();
  expect(log.getByRole("button", { name: /\u6253\u5f00\u5de5\u4f5c\u533a\u4f1a\u8bdd.*Rooms/ })).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => /resume|retry/i.test(op))).toBe(false);
});

it("reports a single interrupted run in plain language without a duplicate failure count", async () => {
  const failed = { ...settledRooms, execution_summary: [
    { ...settledRooms.execution_summary[0], status: "failed", verification_status: undefined },
  ] };
  bridge.request.mockImplementation(async op => ok({
    items: op === "listHyperNotifications" ? [failed, modelFailure] : [],
  }));
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0} />);
  const log = screen.getByRole("log");
  await within(log).findByText(/model request/i);
  expect(log.querySelectorAll(".message.assistant")).toHaveLength(1);
  expect(log.textContent).toContain("I couldn't finish the task");
  expect(log.textContent).not.toContain("1 failed");
  expect(within(log).getByRole("button", { name: "Open workspace conversation · Rooms" })).toBeTruthy();
});

it.each([
  ["blocked", "Verification did not establish all requirements.", "I couldn't verify every requirement with the available evidence."],
  ["failed", "Verification found unresolved defects.", "The checks found issues that still need fixing."],
])("explains a single %s verification outcome once and keeps the workspace link", async (issue, label, reply) => {
  const blocked = { ...modelFailure, source: { ...modelFailure.source, label } };
  const summary = { ...settledRooms, execution_summary: [
    { ...settledRooms.execution_summary[0], status: "failed", verification_status: "incomplete", verification_issue: issue },
  ] };
  bridge.request.mockImplementation(async op => ok({
    items: op === "listHyperNotifications" ? [summary, blocked] : [],
  }));
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0}
    detail={{ id: "rooms", closure: "open", input_revision: 1 }} />);
  const log = screen.getByRole("log");
  await within(log).findByText(reply);
  expect(log.querySelectorAll(".message.assistant")).toHaveLength(1);
  expect(log.textContent).not.toContain("1 failed");
  expect(log.textContent).not.toContain(label);
  expect(within(log).getByRole("button", { name: "Open workspace conversation · Rooms" })).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => op === "getHyperTask")).toBe(false);
});

it("shows a self-checked reply without claiming a formal pass or loading another task", async () => {
  const result = { ...settledRooms.execution_summary[0], verification_status: "not_applicable" };
  const summary = { ...settledRooms, execution_summary: [result], stage_previews: [
    { ...result, id: "m", version: 1, kind: "message", label: "Fixed the import and ran eight tests." },
  ] };
  bridge.request.mockImplementation(async op => ok({
    items: op === "listHyperNotifications" ? [summary] : [],
  }));
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0}
    detail={{ id: "rooms", closure: "completed", input_revision: 1 }} />);
  const log = within(screen.getByRole("log"));
  await log.findByText("Fixed the import and ran eight tests.");
  expect(log.getByRole("button", { name: "Open workspace conversation \u00b7 Rooms" })).toBeTruthy();
  expect(log.queryByText(/verification|verified|passed/i)).toBeNull();
  expect(bridge.request.mock.calls.some(([op]) => ["getMessage", "getHyperTask"].includes(op))).toBe(false);
});

it("keeps contradictory single-task outcomes visible for review", async () => {
  const blocked = { ...modelFailure, source: {
    ...modelFailure.source, label: "Verification did not establish all requirements.",
  } };
  const summary = { ...settledRooms, execution_summary: [
    { ...settledRooms.execution_summary[0], status: "failed", verification_status: "incomplete",
      verification_issue: "failed" },
  ] };
  bridge.request.mockImplementation(async op => ok({
    items: op === "listHyperNotifications" ? [summary, blocked] : [],
  }));
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0} />);
  const log = screen.getByRole("log");
  await within(log).findByText(/1 failed/);
  expect(log.querySelectorAll(".message.assistant")).toHaveLength(2);
});

it("keeps a different work item's failure visible beside an interrupted session", async () => {
  const failed = { ...settledRooms, execution_summary: [
    { ...settledRooms.execution_summary[0], task_id: "another", status: "failed" },
  ] };
  bridge.request.mockImplementation(async op => ok({
    items: op === "listHyperNotifications" ? [modelFailure, failed] : [],
  }));
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0} />);
  const log = screen.getByRole("log");
  await within(log).findByText(/1 failed/);
  expect(log.querySelectorAll(".message.assistant")).toHaveLength(2);
});

it("answers once with the actual outcome when the same revision also publishes a completion count", async () => {
  const result = "You can now book a room. All nine checks passed.";
  const completion = { id: delivered.id, input_revision: 1, published_at: delivered.published_at,
    synthesis: { status: "verified", summary: result } };
  bridge.request.mockImplementation(async op => ok({
    items: op === "listHyperNotifications" ? [settledRooms, delivered] : [],
  }));
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0}
    detail={{ id: "rooms", closure: "completed", completion }} />);
  const log = screen.getByRole("log");
  await within(log).findByText(result);
  expect(log.querySelectorAll(".message.assistant")).toHaveLength(1);
  expect(log.textContent).not.toContain("Objective delivered");
  expect(log.textContent).not.toContain("Workspace execution finished");
  expect(log.textContent).not.toContain("1 completed");
  expect(within(log).getByRole("button", { name: "Open workspace conversation · Rooms" })).toBeTruthy();
});

it("explains an open single-workspace result without presenting a completion count as acceptance", async () => {
  const incomplete = { ...settledRooms, execution_summary: [
    { ...settledRooms.execution_summary[0], verification_status: "incomplete" },
  ] };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [incomplete] : [] }));
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0}
    detail={{ id: "rooms", closure: "open", input_revision: 1 }} />);
  const log = within(screen.getByRole("log"));
  expect(await log.findByText("I received the workspace result, but it hasn't passed formal verification yet."))
    .toBeTruthy();
  expect(log.getByRole("button", { name: "Open workspace conversation · Rooms" })).toBeTruthy();
  expect(log.queryByText("1 completed")).toBeNull();
});

it.each([
  ["failed", "The workspace replied, but some required checks failed."],
  ["blocked", "The workspace replied, but I still need evidence for some requirements."],
  ["stale", "Some verification results are out of date. The current version still needs checking."],
])("explains a recorded %s check without claiming delivery or requesting details", async (issue, reply) => {
  const incomplete = { ...settledRooms, execution_summary: [
    { ...settledRooms.execution_summary[0], verification_status: "incomplete", verification_issue: issue },
  ] };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [incomplete] : [] }));
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0}
    detail={{ id: "rooms", closure: "open", input_revision: 1 }} />);
  const log = within(screen.getByRole("log"));
  expect(await log.findByText(reply)).toBeTruthy();
  expect(log.getByRole("button", { name: "Open workspace conversation · Rooms" })).toBeTruthy();
  expect(log.queryByText("1 completed")).toBeNull();
  expect(bridge.request.mock.calls.some(([op]) => op === "getHyperTask")).toBe(false);
});

it("does not let another revision or a partial result disappear behind an earlier delivery", async () => {
  const incomplete = { ...settledRooms, id: "incomplete", execution_summary: [
    { ...settledRooms.execution_summary[0], verification_status: "incomplete" },
  ] };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications"
    ? [incomplete, { ...settledRooms, semantic_revision: 2 }, delivered] : [] }));
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0} />);
  const log = within(screen.getByRole("log"));
  expect(await log.findByText("Verification incomplete")).toBeTruthy();
  expect(log.getAllByText("1 completed")).toHaveLength(2);
});

function renderSingleDelivery(digest: string, answer: string) {
  const receipt = { id: delivered.id, published_at: delivered.published_at, outcome_count: 1 };
  bridge.request.mockImplementation(async op => {
    if (op === "listHyperNotifications") return ok({ items: [delivered] });
    if (op === "listHyperObjectiveInputs") return ok({ items: [{ id: "input", completions: [receipt] }] });
    if (op === "getMessage") return ok({ id: "answer", role: "assistant", status: "completed",
      session_id: "session", version: 2, content_digest: digest, content_blocks: [{ type: "text", text: answer }] });
    return ok({ items: [] });
  });
  mount(<ConversationMessages objective="rooms" epoch="db" sent={0}
    detail={{ id: "rooms", completion: receipt }} />);
}

it("leads a stage reply with the change and keeps the outcome without the repeated runner boilerplate", async () => {
  const label = "\u5df2\u5728 `schedule` \u5b8c\u6210\u4e86\u53ef\u4ee5\u79bb\u7ebf\u4f7f\u7528\u7684 Python \u9884\u7ea6\u7a0b\u5e8f\uff0c\u63d0\u4f9b\u4e2d\u6587\u8bf4\u660e\u548c\u64cd\u4f5c\u793a\u4f8b\u3002"
    + "\u5b8c\u6574\u6d4b\u8bd5\u547d\u4ee4 `python -m unittest -v test_room.py` \u901a\u8fc7 8/8\uff1b"
    + "\u672c\u6b21\u56de\u5f52\u8986\u76d6\u6240\u6709\u9884\u7ea6\u64cd\u4f5c\u3002".repeat(18)
    + "\u5b9e\u6d4b 10,000 \u7b14\u5199\u5165\u7528\u65f6 41.3 \u79d2\u3002\u5269\u4f59\u9650\u5236\uff1a\u4e0d\u80fd\u8de8\u8bbe\u5907\u540c\u6b65\u3002";
  const update = { id: "live", objective_id: "goal", purpose: "workspace_report", state: "recorded",
    source: { id: "report", kind: "workspace_report", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/41\.3/)).closest(".message.assistant")!;
  expect(bubble.textContent).toMatch(/^\u5df2\u5728 schedule \u5b8c\u6210/);
  expect(bubble.textContent).toContain("8/8");
  expect(bubble.textContent).toContain("\u4e0d\u80fd\u8de8\u8bbe\u5907\u540c\u6b65");
  expect(bubble.textContent).not.toContain("unittest -v");
});

it("keeps the purpose of a regression test in a stage update instead of its internal identifier", async () => {
  const label = "\u9488\u5bf9\u590d\u6838\u6307\u51fa\u7684\u95ee\u9898\uff0c\u5728 project/tests/test_import.py \u65b0\u589e test_import_after_existing_record\uff1a"
    + "\u9a8c\u8bc1\u4e24\u6761\u540c\u540d\u8bb0\u5f55\u5728\u91cd\u65b0\u52a0\u8f7d\u540e\u4ecd\u5404\u81ea\u4fdd\u7559\u3002"
    + "\u5b8c\u6574\u5b9e\u9645\u8fd0\u884c python -m unittest -v test_import.py \u540e 7 \u9879\u5168\u90e8\u901a\u8fc7\uff1b"
    + "\u672c\u8f6e\u68c0\u6d4b\u4fe1\u606f\u3002".repeat(30);
  const update = { id: "live", objective_id: "goal", purpose: "workspace_report", state: "recorded",
    source: { id: "report", kind: "workspace_report", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/7 \u9879/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain("\u4e24\u6761\u540c\u540d\u8bb0\u5f55");
  expect(bubble.textContent).not.toContain("test_import_after_existing_record");
  expect(bubble.textContent).not.toContain("unittest -v");
});

it("keeps a failing run heading and the check it identifies", async () => {
  renderSingleDelivery("sha256:original", [
    "Published CLI.",
    "Context: " + "conflict detection ".repeat(20) + ".",
    "Previous tests passed.",
    "The latest run failed:",
    "- \x60python -m unittest test_booking\x60",
    "Limitations: UTC only.",
  ].join("\n"));
  await screen.findByText(/UTC only/);
  const bubble = screen.getByRole("log").querySelector('[data-message-id="delivery-delivered"]')!;
  expect(bubble.textContent).toContain("latest run failed");
  expect(bubble.textContent).toContain("python -m unittest test_booking");
});

it("pairs a working-directory heading with the actual CLI entry in a condensed reply", async () => {
  renderSingleDelivery("sha256:original", [
    "Released the scheduler.",
    "Implementation: " + "conflict detection ".repeat(20) + ".",
    "12 tests passed. Measured 369.7 bookings/s.",
    "**\u8fd0\u884c\u5165\u53e3**\uff08\u5de5\u4f5c\u76ee\u5f55\u4e3a \x60schedule\x60\uff09\uff1a",
    "- \u6d4b\u8bd5\uff1a\x60python -m unittest -v test_booking\x60",
    "- CLI \u5e2e\u52a9\uff1a\x60python booking.py --help\x60",
    "Limitations: UTC only.",
  ].join("\n"));
  await screen.findByText(/369\.7/);
  const bubble = screen.getByRole("log").querySelector('[data-message-id="delivery-delivered"]')!;
  expect(bubble.textContent).toContain("schedule");
  expect(bubble.textContent).toContain("python booking.py --help");
  expect(bubble.textContent).not.toMatch(/\uff1a\u3002|unittest/u);
});

it("keeps sentences intact when condensing a long delivery into a conversational answer", async () => {
  renderSingleDelivery("sha256:original", [
    "The room scheduler is ready.",
    "- **Entry:** \`rooms/booking.py\`.",
    "- Implementation: " + "resource allocation ".repeat(20) + ".",
    "- **Tests:** 9 tests passed.",
    "- **Limitations:** Dates use UTC.",
  ].join("\n"));
  await screen.findByText(/9 tests passed/);
  const bubble = screen.getByRole("log").querySelector('[data-message-id="delivery-delivered"]')!;
  expect(bubble.textContent).toContain("9 tests passed.");
  expect(bubble.textContent).toContain("Dates use UTC.");
  expect(bubble.textContent).not.toContain("\u2026");
  expect(bubble.textContent).not.toContain("Tests:");
});

it("keeps measurement scope and all parts of a short limitation together", async () => {
  const label = "\u5df2\u5728\u5de5\u4f5c\u533a\u5185\u4ea4\u4ed8\u79bb\u7ebf\u5de5\u5177\u548c\u81ea\u52a8\u5316\u6d4b\u8bd5\u3002\n"
    + "\u9a8c\u8bc1\u7ed3\u679c\uff1a14 \u9879\u529f\u80fd\u6d4b\u8bd5\u901a\u8fc7\u3002\u53e6\u6709\u5df2\u6838\u5bf9\u7684\u6d4b\u8bd5\u8bb0\u5f55\u3002".repeat(7)
    + "\u5b9e\u6d4b\u541e\u5410\uff1a10000 \u6b21\u8017\u65f6 21.533 \u79d2\uff0c\u7ea6 464.41 \u6b21/\u79d2\uff1b\u5355\u8fdb\u7a0b\u6d4b\u91cf\uff0c\u4e0d\u542b CLI \u542f\u52a8\u5f00\u9500\u3002\n"
    + "\u8fd0\u884c\u5165\u53e3\uff1a`app.py`\u3002\n"
    + "\u5269\u4f59\u9650\u5236\uff1a\u65f6\u95f4\u4e0d\u542b\u65f6\u533a\uff1b\u5bfc\u51fa\u7684\u65e5\u5fd7\u4e0d\u80fd\u6062\u590d\u5e42\u7b49\u8868\uff1b\u4e0d\u652f\u6301\u591a\u673a\u5171\u4eab\u3002";
  const update = { id: "limits", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { kind: "workspace_report", id: "report", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/464\.41/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain("\u4e0d\u542b CLI \u542f\u52a8\u5f00\u9500");
  expect(bubble.textContent).toContain("\u5bfc\u51fa\u7684\u65e5\u5fd7\u4e0d\u80fd\u6062\u590d\u5e42\u7b49\u8868");
  expect(bubble.textContent).toContain("\u4e0d\u652f\u6301\u591a\u673a\u5171\u4eab");
  expect(bubble.textContent).toContain("app.py");
});

it("keeps the requested rate, test count, entry and limits without splitting a receipt into prose", async () => {
  const label = "\u5df2\u5728\u672c\u5730\u5b8c\u6210\u79bb\u7ebf\u65e5\u7a0b\u5de5\u5177\u3001README \u548c\u81ea\u52a8\u5316\u6d4b\u8bd5\u3002"
    + "\u8fd0\u884c `python -m unittest -v test_schedule.py`\uff08cwd=project\uff1bprocess_id=process_123456789012345678901234567890ab\uff09\uff0c"
    + "9 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7\uff0c\u8017\u65f6 6.290 \u79d2\uff1b"
    + "\u5305\u542b\u8de8\u5929\u3001\u6539\u671f\u3001\u91cd\u653e\u548c\u5e76\u53d1\u7ade\u4e89\u68c0\u67e5\u3002".repeat(8)
    + "\u56fa\u5b9a\u79cd\u5b50 1213 \u7684 10,000 \u6b21\u9884\u7ea6\u5b9e\u6d4b 5.354 \u79d2\u30011,867.6 \u6b21/\u79d2\uff08\u540c\u4e00\u6d4b\u8bd5\u8f93\u51fa\uff09\u3002"
    + "\u8fd0\u884c\u5165\u53e3\u4e3a `python app.py --db db.sqlite3`\uff1b\u6d4b\u8bd5\u5165\u53e3\u4e3a `python -m unittest -v test_schedule.py`\u3002"
    + "README \u8bb0\u5f55\u5355\u673a\u90e8\u7f72\u548c\u65f6\u533a\u9650\u5236\u3002\u72ec\u7acb\u9a8c\u6536\u5c1a\u672a\u5b8c\u6210\u3002";
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { id: "report", kind: "workspace_report", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/9 \u9879\u6d4b\u8bd5/)).closest(".message.assistant")!;
  expect(bubble.textContent).not.toMatch(/process_id|process_123|cwd=|unittest/);
  expect(bubble.textContent).toContain("6.290");
  expect(bubble.textContent).toContain("5.354");
  expect(bubble.textContent).toContain("1,867.6");
  expect(bubble.textContent).toContain("python app.py");
  expect(bubble.textContent).toContain("\u65f6\u533a\u9650\u5236");
  expect(bubble.textContent).toContain("Awaiting acceptance");
});

it("leads with the working entry and a plain test result when a verbose runner reports success", async () => {
  const label = "\u5df2\u5b8c\u6210\u9884\u7ea6\u5de5\u5177\uff1a\x60python schedule --db <db> ...\x60 \u4e3a CLI \u5165\u53e3\uff0c"
    + "\u542b README \u548c SQLite \u65e5\u5fd7\uff0c\u652f\u6301\u8de8\u65e5\u9884\u7ea6\u548c\u91cd\u653e\u3002"
    + "\u6700\u7ec8 verbose unittest \u8fdb\u7a0b \x60process_123456789012345678901234567890ab\x60 \u5168\u90e8 9 \u9879\u901a\u8fc7\uff1b"
    + "\u8986\u76d6\u9884\u7ea6\u3001\u6539\u671f\u3001\u53d6\u6d88\u3001\u5e42\u7b49\u4e0e\u91cd\u653e\u3002".repeat(12)
    + "10,000 \u6b21\u9884\u7ea6\u6d4b\u8bd5\u5b9e\u6d4b 4.535 \u79d2\uff0c\u7ea6 2,205.0 \u6b21/\u79d2\u3002"
    + "\u5c1a\u6709\u9650\u5236\uff1a\u4ec5\u652f\u6301\u5355\u673a SQLite\u3002";
  const update = { id: "first", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { id: "report", kind: "workspace_report", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/2,205.0/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain("python schedule --db <db>");
  expect(bubble.textContent).toContain("\u8fd0\u884c\u5165\u53e3");
  expect(bubble.textContent).toContain("\u7528\u65f6 4.535");
  expect(bubble.textContent).toContain("9 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7");
  expect(bubble.textContent).not.toMatch(/unittest|verbose|process_|\u8fdb\u7a0b/);
  expect(bubble.textContent).toContain("\u5355\u673a SQLite");
  expect(bubble.textContent).toContain("Awaiting acceptance");
});

it("keeps a repair and its measured runtime without the command or an orphaned receipt", async () => {
  const label = "\u4fee\u590d\u4e86\u67e5\u8be2 9999-12-31 \u65f6\u7684\u6ea2\u51fa\u3002"
    + "\u8865\u5145\u65e5\u671f\u8fb9\u754c\u68c0\u67e5\u3002".repeat(13)
    + "\u6700\u7ec8 \x60python -m unittest discover -s plan/tests -p test_*.py -v\x60 "
    + "11 \u9879\u5168\u901a\u8fc7\uff086.881 \u79d2\uff09\uff0c\u6536\u636e \x60process_123456789012345678901234567890ab\x60\u3002"
    + "10,000 \u6b21\u9884\u7ea6\u5b9e\u6d4b 4.625 \u79d2\u3002";
  const update = { id: "fix", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { id: "report", kind: "workspace_report", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/4.625/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain("9999-12-31");
  expect(bubble.textContent).toContain("11 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7");
  expect(bubble.textContent).toContain("6.881");
  expect(bubble.textContent).not.toMatch(/\u6536\u636e|process_|unittest|test_\*/);
});

it("keeps the name of a new test when the next clause reports a failure", async () => {
  const label = "\u65b0\u589e\u547d\u540d\u6d4b\u8bd5 \x60test_restore\x60\uff0c"
    + "\u4f46\u6062\u590d\u8bb0\u5f55\u5931\u8d25\u3002";
  const update = { id: "failed", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { id: "report", kind: "workspace_report", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/\u6062\u590d\u8bb0\u5f55\u5931\u8d25/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain("test_restore");
});

it("retains what the new restart test demonstrated without showing internal receipt labels", async () => {
  const label = "\u5df2\u8865\u9f50\u91cd\u542f\u91cd\u653e\u68c0\u67e5\uff1a\u65b0\u589e\u547d\u540d\u6d4b\u8bd5 "
    + "\x60test_restart_and_replay_after_projection_loss\x60\uff0c\u6e05\u9664\u6295\u5f71\u540e\u91cd\u653e\u4e8b\u4ef6\uff0c"
    + "\u7528\u53e6\u4e00\u4e2a\u8fdb\u7a0b\u67e5\u8be2\u6838\u5bf9\u6062\u590d\u8bb0\u5f55\u3002"
    + "\u6536\u636e \x60process_123456789012345678901234567890ab\x60 \u6267\u884c\u5168\u90e8 12 \u9879 verbose unittest "
    + "\u5747\u901a\u8fc7\uff087.322 \u79d2\uff09\u3002"
    + "10,000 \u6b21\u9884\u7ea6\u5b9e\u6d4b 4.665 \u79d2\u3002" + "Tool notes. ".repeat(10);
  const update = { id: "restart", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { id: "report", kind: "workspace_report", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/4.665/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain("\u6062\u590d\u8bb0\u5f55");
  expect(bubble.textContent).toContain("12 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7");
  expect(bubble.textContent).toContain("7.322");
  expect(bubble.textContent).not.toMatch(/\u6536\u636e|verbose|unittest|test_restart/);
});

it("reads naturally when a test result wraps its receipt in a preposition", async () => {
  const label = "\u4fee\u590d\u4e86\u65e5\u671f\u8fb9\u754c\u3002"
    + "\u4fee\u590d\u540e\u805a\u7126\u7528\u4f8b \x60process_123456789012345678901234567890ab\x60 \u7684 3 \u9879\u901a\u8fc7\uff1b"
    + "\u6574\u5957 \x60python -m unittest -v test_booking.py\x60 \u5728 \x60process_123456789012345678901234567890ab\x60 \u4e2d 12 \u9879\u901a\u8fc7\u3002";
  const update = { id: "progress", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { id: "report", kind: "workspace_report", report_kind: "result", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/12 \u9879/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain("\u4fee\u590d\u4e86\u65e5\u671f\u8fb9\u754c");
  expect(bubble.textContent).toContain("3 \u9879");
  expect(bubble.textContent).toContain("12 \u9879\u6d4b\u8bd5\u901a\u8fc7");
  expect(bubble.textContent).not.toMatch(/process_|unittest|\u5728\s*\u4e2d|\s\u7684\s/);
});

it("keeps a warning visible even when the long report starts with successful checks", async () => {
  const warning = "The release is blocked because the export dropped two invoices.";
  renderSingleDelivery("sha256:original",
    "All 9 automated checks passed. " + "Technical notes. ".repeat(20) + warning);
  const bubble = (await screen.findByText(/dropped two invoices/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain(warning);
  expect(bubble.textContent).toContain("All 9 automated checks passed.");
});

it("anchors a quote of the folded execution count to the matching delivery", async () => {
  const context = clientContext();
  const completion = { id: delivered.id, published_at: delivered.published_at,
    synthesis: { status: "verified", summary: "The check is complete." } };
  bridge.request.mockImplementation(async op => ok({
    items: op === "listHyperNotifications" ? [delivered, settledRooms] :
      op === "listHyperConversationTurns" ? [{ id: "follow-up", text: "Which room?", status: "reply",
        reply: "Room A.", reply_to: { message_id: "notice-finished", objective_id: "rooms", excerpt: "1 completed" } }] : [],
  }));
  mount(<ConversationMessages conversation="chat" objective="rooms" epoch="db" sent={0}
    detail={{ id: "rooms", completion }} />, context);
  const log = within(screen.getByRole("log"));
  const anchor = await log.findByText("The check is complete.");
  fireEvent.click(log.getByRole("button", { name: "Jump to quoted message" }));
  expect(document.activeElement).toBe(anchor.closest(".message.assistant"));
});

it("summarizes the pinned result when one workspace delivers without a separate synthesis", async () => {
  renderSingleDelivery("sha256:original", [
    "Booking system completed.",
    "- **Entry:** `rooms/booking.py`.",
    "- Implementation: " + "room selection ".repeat(22) + ".",
    "- **Tests:** 9 passed.",
    "- **Benchmark:** 10,000 bookings in 38.847 seconds, 257.4 bookings/s.",
    "- **Limitations:** UTC only.",
  ].join("\n"));
  const result = await screen.findByText(/257\.4 bookings/);
  const bubble = result.closest<HTMLElement>(".message.assistant")!;
  expect(bubble.getAttribute("data-message-id")).toBe("delivery-delivered");
  expect(bubble.textContent).not.toContain("Objective delivered");
  expect(bubble.textContent).toContain("rooms/booking.py");
  expect(bubble.textContent).toContain("9 passed");
  expect(bubble.textContent).toContain("UTC only");
  expect(bubble.textContent).not.toContain("room selection");
  expect(within(bubble).getByRole("button", { name: "Open workspace conversation · Rooms" })).toBeTruthy();
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperNotificationSources")).toBe(false);
});

it("does not substitute an edited workspace reply for the verified delivery", async () => {
  renderSingleDelivery("sha256:edited", "Unrelated edited version.");
  await screen.findByRole("button", { name: "Open workspace conversation · Rooms" });
  expect(bridge.request.mock.calls.some(([op]) => op === "getMessage")).toBe(true);
  expect(screen.queryByText("Unrelated edited version.")).toBeNull();
});

it("keeps the full test name when an inline code span contains its own sentence delimiter", async () => {
  const scenario = "failed localStorage write creates no phantom undo entry; next save and reload stay consistent";
  const source = {
    kind: "workspace_report", report_kind: "result", id: "report", workspace_id: "room",
    label: "All 6 tests passed, including `" + scenario + "`. " + "Additional observations. ".repeat(12)
      + "Limitation: full desktop replay not rerun.",
  };
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report", source };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const reply = (await screen.findByText(/All 6 tests passed/)).closest(".message.assistant")!;
  expect(reply.querySelector("code")?.textContent).toBe(scenario);
  expect(reply.textContent).toContain("full desktop replay not rerun");
});

it("does not let a long passing test name displace the limit on what was rerun", async () => {
  const label = "Updated storage recovery and added assertions. "
    + "Evidence: `node --test --test-reporter=spec tests/core.test.js tests/app.test.js` passed 6/6, "
    + "including `failed localStorage write creates no phantom undo entry; next save and reload stay consistent`. "
    + "The final full desktop and narrow workflows were not rerun after the repair.";
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { kind: "workspace_report", id: "report", report_kind: "result", workspace_id: "room", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const reply = (await screen.findByText(/passed 6\/6/)).closest(".message.assistant")!;
  expect(reply.textContent).toContain("not rerun after the repair");
  expect(reply.textContent).not.toContain("phantom undo");
});

it("keeps the measurement when a standalone process reference follows the test command", async () => {
  const source = {
    kind: "workspace_report", report_kind: "result", id: "report", workspace_id: "room",
    label: "Delivered a booking CLI. Test command `python -m unittest -v test_rooms.py` passed 8/8, "
      + "process `process_bb65f6eedc594dca99337a122b31223a`; " + "Internal detail. ".repeat(18)
      + "Measured 246.2 bookings/s. Limitation: UTC only.",
  };
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report", source };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const reply = (await screen.findByText(/Delivered a booking CLI/)).closest(".message.assistant")!;
  expect(reply.textContent).not.toContain("process_");
  expect(reply.textContent).toContain("python -m unittest -v test_rooms.py");
  expect(reply.textContent).toContain("246.2 bookings/s");
});

it("prioritizes numeric results over a long implementation preamble in a stage update", async () => {
  const label = "Applied the changes and verified " + "independent relationships, ".repeat(5)
    + "then checked stored quantities. All 9 tests passed. Measured 257.4 bookings/s. Limitation: UTC only.";
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report",
    source: { kind: "workspace_report", report_kind: "result", id: "report", workspace_id: "room", label } };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const log = await screen.findByRole("log");
  await within(log).findByText(/UTC only/);
  expect(log.textContent).toContain("9 tests passed");
  expect(log.textContent).toContain("257.4 bookings/s");
  expect(log.textContent).not.toContain("independent relationships");
});

it("keeps measured results and caveats in a short update without exposing process handles", async () => {
  const source = {
    kind: "workspace_report", report_kind: "result", id: "report", workspace_id: "room",
    label: "Delivered a booking CLI. " + "Implementation detail. ".repeat(13)
      + "9 tests passed (process_19be812605c24ac6af20f6c7834e5a45). "
      + "Measured 1,833.4 bookings/s. Limitation: local databases only.",
  };
  const notice = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report", source };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [notice] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const reply = (await screen.findByText(/Delivered a booking CLI/)).closest(".message.assistant")!;
  expect(reply.textContent).toContain("9 tests passed");
  expect(reply.textContent).toContain("1,833.4 bookings/s");
  expect(reply.textContent).toContain("Limitation: local databases only");
  expect(reply.textContent).not.toContain("process_");
  expect(reply.textContent!.length).toBeLessThan(250);
});

it.each([
  ["an executor clause", "\u6700\u8fd1\u4e00\u6b21\u771f\u5b9e\u8fd0\u884c\u7531 process_0916603b21084a6daca352d8811d1685 "
    + "\u6267\u884c\uff0c10 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7\uff0828.014 \u79d2\uff09\u3002",
    "\u6700\u8fd1\u4e00\u6b21\u771f\u5b9e\u8fd0\u884c\uff0c10 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7\uff0828.014 \u79d2\uff09\u3002"],
  ["a space-delimited receipt label", "1 \u9879\u901a\u8fc7\uff0c\u7528\u65f6 0.207 \u79d2\uff0cprocess_id "
    + "\x60process_a3853df5274244858a483e0403b05daf\x60\u3002\u672a\u91cd\u8dd1\u5176\u4ed6\u6d4b\u8bd5\u3002",
    "1 \u9879\u901a\u8fc7\uff0c\u7528\u65f6 0.207 \u79d2\u3002\u672a\u91cd\u8dd1\u5176\u4ed6\u6d4b\u8bd5\u3002"],
  ["a receipt label next to a failure", "2 failed, process_id: process_0916603b21084a6daca352d8811d1685. Not verified.",
    "2 failed. Not verified."],
  ["a receipt before a result", "Run\uff0cprocess_id \x60process_0916603b21084a6daca352d8811d1685\x60\uff1a2 failed.",
    "Run\uff1a2 failed."],
  ["a parenthesized receipt", "2 failed\uff08process_id \x60process_0916603b21084a6daca352d8811d1685\x60\uff09.",
    "2 failed."],
])("removes %s together with the internal process handle in an update", async (_, label, expected) => {
  const source = { id: "report", kind: "workspace_report", report_kind: "result", label };
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report", source };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = await screen.findByText(/28\.014|0\.207|2 failed/u);
  expect(bubble.textContent).toBe(expected);
});

it("keeps the test count and review gap without dangling inline receipt labels", async () => {
  const key = "process_" + "e".repeat(32);
  const pending = "\u672a\u53d6\u5f97\u65b0\u7684\u72ec\u7acb\u590d\u6838";
  const label = "\u5df2\u4fee\u590d\u65e5\u671f\u4e0a\u754c\u3002\u5b8c\u6574\u547d\u540d\u6d4b\u8bd5\u8bb0\u5f55 "
    + key + "\uff1a13 \u9879\u901a\u8fc7\u300130.132 \u79d2\u3002"
    + "\u590d\u7528\u57fa\u51c6\u8bb0\u5f55 " + key + "\uff08451.08 \u6b21/\u79d2\uff09\u3002"
    + "Details. ".repeat(30) + pending + "\u3002";
  const source = { id: "report", kind: "workspace_report", report_kind: "result", label };
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report", source };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/30\.132/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain("13 \u9879\u6d4b\u8bd5\u901a\u8fc7");
  expect(bubble.textContent).toContain("451.08");
  expect(bubble.textContent).toContain(pending);
  expect(bubble.textContent).not.toMatch(/process_|\u8bb0\u5f55\s+[\uff1a\uff08]/u);
});

it("keeps the actual fix and pending decision when stage results list assertion receipts", async () => {
  const id = "process_" + "d".repeat(32);
  const fix = "\u53d1\u73b0\u5e76\u4fee\u590d\u4e2d\u6587 README \u7684 Windows PowerShell \u793a\u4f8b";
  const pending = "\u670d\u52a1\u8bc1\u636e\u7ed1\u5b9a\u963b\u585e\u672a\u53d6\u5f97\u65b0\u7684\u670d\u52a1\u8ba4\u5b9a";
  const label = fix + "\uff1a\u539f\u6765\u7684 JSON \u5f15\u53f7\u4e22\u5931\uff1b\u73b0\u4f7f\u7528\u539f\u6837\u4f20\u53c2\u3002"
    + "\u68c0\u67e5\u4e86\u6587\u6863\u548c\u547d\u4ee4\u884c\uff1b\x60" + id + "\x60 \u901a\u8fc7\uff08\u65ad\u8a00 \x60E123456789abc\x60\uff09\u3002"
    + "\u56db\u9879 CLI \u6d4b\u8bd5\u5747\u901a\u8fc7\uff1a\x60" + id + "\x60\uff0c\u65ad\u8a00\u5206\u522b\u4e3a \x60Eabc123456789\x60\u3001\x60E123456789abc\x60\u3002"
    + "Details. ".repeat(22) + "\u57fa\u51c6 471.83 \u6b21/\u79d2\u3002\u6b64\u524d" + pending + "\uff1b\u72ec\u7acb\u590d\u6838\u989d\u5ea6\u5df2\u7528\u5b8c\uff0c\u4e0d\u5ba3\u79f0\u5df2\u5b8c\u6210\u6b63\u5f0f\u9a8c\u6536\u3002";
  const source = { id: "report", kind: "workspace_report", report_kind: "result", label };
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report", source };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const reply = (await screen.findByText(/471\.83/)).closest(".message.assistant")!;
  expect(reply.textContent).toContain(fix);
  expect(reply.textContent).toContain(pending);
  expect(reply.textContent).not.toMatch(/E[0-9a-f]{12}|process_|\uff1a\uff0c|\uff08\u65ad\u8a00/u);
});

it("keeps the unproven concurrency condition when a receipt follows a successful suite", async () => {
  const gap = "\u5f53\u524d\u6d4b\u8bd5\u5c1a\u4e0d\u80fd\u8bc1\u660e\u4e24\u8fdb\u7a0b\u5747\u5df2\u8fdb\u5165\u9501\u7b49\u5f85";
  const success = "16 \u9879\u6d4b\u8bd5\u5168\u90e8\u901a\u8fc7";
  const id = "process_0916603b21084a6daca352d8811d1685";
  const label = "Checked SQLite. " + "Detailed setup. ".repeat(20) + success + "\uff1a" + id + "\uff1b"
    + "Recorded evidence. \u57fa\u51c6\u56de\u6267 " + id + "\uff1a489.40 \u6b21/\u79d2\u3002"
    + gap + "\uff1b" + "Details. ".repeat(12);
  const source = { id: "report", kind: "workspace_report", report_kind: "result", label };
  const update = { id: "stage", objective_id: "goal", state: "recorded", purpose: "workspace_report", source };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const reply = (await screen.findByText(/489\.40/)).closest(".message.assistant")!;
  expect(reply.textContent).toContain(gap);
  expect(reply.textContent).toContain(success + "\u3002");
  expect(reply.textContent).toContain("\u57fa\u51c6\uff1a489.40");
  expect(reply.textContent).not.toContain(id);
});

it("keeps the scope of a successful targeted recheck ahead of earlier suite results", async () => {
  const test = "test_two_independent_processes_compete_for_one_room_only_one_wins";
  const scope = "\u672c\u6b21\u53ea\u4fee\u6539\u7ade\u4e89\u6d4b\u8bd5\uff0c"
    + "\u672a\u91cd\u8dd1\u5176\u4ed6\u6d4b\u8bd5\u6216\u57fa\u51c6\u3002";
  const label = "Contender observations: " + "Independent subprocess results. ".repeat(9)
    + "\u5df2\u5b9a\u5411\u5b9e\u9645\u91cd\u8dd1\uff1a\x60python -m unittest -v test_booking.Tests." + test
    + "\x60\uff0c1 \u9879\u901a\u8fc7\uff0c\u7528\u65f6 0.207 \u79d2\u3002"
    + "\u6b64\u524d\u5b8c\u6574 10 \u9879\u6d4b\u8bd5\u5957\u4ef6\u901a\u8fc7\uff1b" + scope;
  const source = { id: "report", kind: "workspace_report", report_kind: "result", label };
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report", source };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  const bubble = (await screen.findByText(/0\.207/)).closest(".message.assistant")!;
  expect(bubble.textContent).toContain(scope);
  expect(bubble.textContent).toContain("1 \u9879\u901a\u8fc7");
  expect(bubble.textContent).not.toContain(test);
});

it("keeps a validation command beside a measurement but drops its internal handle", async () => {
  const source = {
    kind: "workspace_report", report_kind: "result", id: "report", workspace_id: "room",
    label: "9/9 passed \uff08python -m unittest -v\uff0cprocess_83d64630159c4f2d82492d6d8727d3c9\uff09."
      + " Measured 1,856.61 bookings/s (\x60python benchmark.py\x60, process_c7b4f0976c534573a8fa400f9c2536bc).",
  };
  const update = { id: "live", objective_id: "goal", state: "recorded", purpose: "workspace_report", source };
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperNotifications" ? [update] : [] }));
  mount(<ConversationMessages objective="goal" epoch="db" sent={0} />);
  expect((await screen.findByText(/9\/9 passed/)).textContent).toBe(
    "9/9 passed \uff08python -m unittest -v\uff09. Measured 1,856.61 bookings/s (python benchmark.py).",
  );
});

it("shows incomplete verification on the finished task and retires only its earlier pending label", async () => {
  const report = {
    id: "early", objective_id: "release", purpose: "workspace_report", state: "recorded",
    published_at: "2026-12-07T01:50:00Z", semantic_revision: 1,
    source: { kind: "workspace_report", report_kind: "result", id: "booking", task_id: "room-task",
      label: "Room booking ready.", workspace_id: "room", workspace_name: "Room", session_id: "room-session" },
  };
  const settled = {
    id: "settled", objective_id: "release", purpose: "execution_summary", state: "recorded",
    semantic_revision: 1, published_at: "2026-12-07T02:00:00Z",
    execution_summary: [{ task_id: "room-task", workspace_id: "room", workspace_name: "Room",
      session_id: "room-session", status: "completed", verification_status: "incomplete" }],
  };
  const newer = { ...report, id: "other", published_at: "2026-12-07T03:00:00Z",
    source: { ...report.source, id: "next", label: "Another update." } };
  bridge.request.mockImplementation(async op => ok({
    items: op === "listHyperNotifications" ? [newer, settled, report] : [],
  }));
  mount(<ConversationMessages objective="release" epoch="db" sent={0} />);
  const summary = (await screen.findByText("1 completed")).closest(".message.assistant")!;
  expect(summary.textContent).toContain("Verification incomplete");
  const earlier = screen.getByText("Room booking ready.").closest(".message.assistant")!;
  expect(earlier.textContent).not.toContain("Awaiting acceptance");
  expect(screen.getByText("Another update.").closest(".message.assistant")!.textContent)
    .toContain("Awaiting acceptance");
});

it("shows live execution results independently of the acceptance status", async () => {
  const context = clientContext();
  const summary = {
    id: "settled-run", objective_id: "release", purpose: "execution_summary", state: "recorded",
    semantic_revision: 1, published_at: "2026-12-07T02:00:00Z",
    execution_summary: [
      { task_id: "web-task", workspace_id: "web", workspace_name: "Web",
        session_id: "web-chat", status: "completed" },
      { task_id: "api-task", workspace_id: "api", workspace_name: "API",
        session_id: "api-chat", status: "failed" },
      { task_id: "data-task", workspace_id: "data", workspace_name: "Data",
        session_id: null, status: "incomplete" },
    ],
  };
  let finished = false;
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "listHyperObjectiveInputs") return ok({ items: [{ id: "order", text: "Inspect the release." }] });
    if (op === "listHyperNotifications" && options.query.include_execution_summaries && finished)
      return ok({ items: [summary] });
    return ok({ items: [] });
  });
  mount(<ConversationMessages objective="release" epoch="db" sent={0}
    detail={{ id: "release", closure: "open", input_revision: 1 }} />, context);
  const log = within(screen.getByRole("log"));
  await log.findByText("Inspect the release.");
  finished = true;
  context.api.refresh("listHyperNotifications", { objective_id: "release" });
  expect(await log.findByText("Workspace execution finished")).toBeTruthy();
  expect(log.getByText("1 completed")).toBeTruthy();
  expect(log.getByText("1 failed")).toBeTruthy();
  expect(log.getByText("1 unfinished")).toBeTruthy();
  expect(log.getByText("Objective not yet accepted")).toBeTruthy();
  expect(log.queryByText("Objective delivered")).toBeNull();
  expect(log.queryByRole("button", { name: "Open workspace conversation · Data" })).toBeNull();
  expect(log.getByText("Data")).toBeTruthy();
  fireEvent.click(log.getByRole("button", { name: "Open workspace conversation · API" }));
  expect(context.selectWorkspace).toHaveBeenCalledWith("api");
  expect(context.selectSession).toHaveBeenCalledWith("api-chat", undefined);
});

it("explains an invalid coordination reply and keeps its retry on the original message", () => {
  mount(<ConversationTurn row={{ id: "turn", text: "Review the ledger.", status: "failed",
    reason: "structured_validation_failed" }} epoch="db" />);
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toContain("The model returned an unreadable decision. Retry this message.");
  expect(within(alert).getByRole("button", { name: "Retry" })).toBeTruthy();
});

it("shows accepted chat activity in the assistant turn and replaces it with the formatted reply", () => {
  const turn = { id: "turn", conversation_id: "chat", text: "Review **inventory**", status: "pending" };
  const update = mount(<ConversationTurn row={turn} epoch="db" />);
  const assistant = () => within(screen.getByRole("group", { name: "HyperAgent" }));
  expect(assistant().getByRole("status", { name: "Run activity" }).textContent).toMatch(/reply/i);
  expect(assistant().queryByRole("time")).toBeNull();
  const user = within(screen.getByRole("group", { name: "You" }));
  expect(user.getByRole("strong").textContent).toBe("inventory");
  update(<ConversationTurn row={{ ...turn, activity: "running" }} epoch="db" />);
  expect(assistant().getByRole("status", { name: "Run activity" }).textContent).toBe("Thinking...");
  update(
    <ConversationTurn
      row={{
        ...turn,
        status: "reply",
        reply: "### Inventory review",
        model_ref: "official/model",
        responded_at: "2026-12-01T09:00:00Z",
      }}
      epoch="db"
    />,
  );
  expect(assistant().getByRole("heading", { name: "Inventory review" })).toBeTruthy();
  expect(assistant().getByRole("time").getAttribute("datetime")).toBe("2026-12-01T09:00:00Z");
  expect(screen.getByTitle("model")).toBe(screen.getByRole("group", { name: "HyperAgent" }));
  expect(assistant().queryByRole("status", { name: "Run activity" })).toBeNull();
});

it("shows planning activity only for the current live instruction and stops it when coordination pauses", async () => {
  const rows = [2, 1].map((revision) => ({
    id: "input-" + revision,
    issuer_kind: "user",
    text: "Request " + revision,
    input_revision: revision,
    planning: { status: "planning", input_revision: revision },
    delivery_state: "planning",
  }));
  bridge.request.mockResolvedValue(ok({ items: rows }));
  const history = (active: boolean) => (
    <ConversationMessages objective="release" epoch="db" sent={0} revision={2} live={active} />
  );
  const update = mount(history(true));
  const log = within(screen.getByRole("log"));
  await log.findByText("Request 2");
  const activity = log.getByRole("status", { name: "Run activity" });
  expect(activity.textContent).toContain("Thinking...");
  expect(activity.closest('[aria-label="HyperAgent"]')).toBeTruthy();
  update(history(false));
  expect(log.queryByRole("status", { name: "Run activity" })).toBeNull();
});

it("shows each work item's own execution state beside the chat", async () => {
  const goal = {
    id: "release",
    title: "Release audit",
    input_revision: 1,
    intent: "active",
    closure: "open",
    work_item_count: 102,
    planning: { status: "proposed", input_revision: 1 },
  };
  const targets = ["Service", "Web"].map((name) => ({
    id: "target-" + name,
    state: "registered",
    outcome: "Check " + name,
    workspace: { id: name, name },
    work_item_id: "task-" + name,
    instruction_received: true,
  }));
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "db"]), goal.id);
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "db", enabled: true });
    if (op === "getHyperObjective") return ok(goal);
    if (op === "listHyperObjectiveInputs")
      return ok({
        items: [
          {
            id: "source",
            text: "Check both projects.",
            issuer_kind: "user",
            input_revision: 1,
            planning: { ...goal.planning, summary: "Check the release." },
          },
        ],
      });
    if (op === "listHyperTargetResolutions") return ok({ items: targets });
    if (op === "listHyperTasks" && options.query?.objective_id === goal.id)
      return ok({
        items: targets.map((row, index) => ({
          id: row.work_item_id,
          objective_id: goal.id,
          workspace_id: row.workspace.id,
          workspace_name: row.workspace.name,
          outcome: row.outcome,
          activity: index ? "waiting_approval" : "running",
        })),
      });
    return ok({ items: [] });
  });
  mount(<HyperAgentPage />);
  const log = within(await screen.findByRole("log"));
  const activity = within(await screen.findByRole("complementary", { name: "Activity" }));
  const service = within(await activity.findByRole("button", { name: /Check Service.*Running/ }));
  const web = within(activity.getByRole("button", { name: /Check Web.*Waiting for approval/ }));
  expect(service.getByText("Running")).toBeTruthy();
  expect(web.getByText("Waiting for approval")).toBeTruthy();
  expect(web.queryByText("Running")).toBeNull();
  expect(log.getByText("Check both projects.")).toBeTruthy();
  expect(log.queryByText("Waiting for approval")).toBeNull();
});


it("keeps the actual launch command alongside measurements and limitations in a short delivery", async () => {
  renderSingleDelivery("sha256:original", [
    "\u5df2\u5728 `sundial-1220a` \u4ea4\u4ed8\u79bb\u7ebf\u547d\u4ee4\u884c\u7cfb\u7edf\u3001\u4e2d\u6587 README \u548c\u81ea\u52a8\u5316\u6d4b\u8bd5\uff0c\u9a8c\u6536\u901a\u8fc7\u3002",
    "",
    "- **\u6d4b\u8bd5\uff1a**13 \u9879\u529f\u80fd\u6d4b\u8bd5\u901a\u8fc7\uff0c\u8986\u76d6\u8de8\u5929\u3001\u8fb9\u754c\u76f8\u63a5\u3001\u91cd\u542f\u91cd\u653e\u53ca\u53cc\u8fdb\u7a0b\u7ade\u4e89\u3002\u6539\u671f\u5931\u8d25\u524d\u540e\u7684\u5b8c\u6574\u9884\u7ea6\u5217\u8868\u4e00\u81f4\uff0c\u968f\u540e\u6709\u6548\u6539\u671f\u6210\u529f\u3002",
    "- **\u541e\u5410\u91cf\uff1a**\u56fa\u5b9a\u79cd\u5b50 1220 \u4e0b\uff0c10,000 \u6b21\u9884\u7ea6\u5168\u90e8\u63d0\u4ea4\uff0c\u8017\u65f6 21.782 \u79d2\uff0c\u7ea6 **459.09 \u6b21/\u79d2**\u3002\u8fd9\u662f\u5355\u8fdb\u7a0b\u76f4\u63a5\u8c03\u7528\u5b9e\u73b0\u7684\u6d4b\u91cf\uff0c\u4e0d\u5305\u542b\u9010\u6b21\u542f\u52a8 CLI \u6216\u5e76\u53d1\u3002",
    "- **\u8fd0\u884c\u5165\u53e3\uff1a**\u5728\u8be5\u5b50\u76ee\u5f55\u4e2d\u6267\u884c `python -B sundial.py --help`\u3002\u6d4b\u8bd5\u547d\u4ee4\u4e3a `python -B -m unittest -v test_sundial` \u548c `python -B -m unittest -v test_benchmark`\u3002",
    "- **\u9650\u5236\uff1a**\u65f6\u95f4\u4e0d\u542b\u65f6\u533a\uff1b\u65e0\u8eab\u4efd\u8ba4\u8bc1\u6216\u56fe\u5f62\u754c\u9762\uff1b\u4e8b\u4ef6\u4e0e\u72b6\u6001\u4fdd\u5b58\u5728\u540c\u4e00\u6570\u636e\u5e93\u4e2d\uff0c\u4e0d\u6784\u6210\u72ec\u7acb\u5907\u4efd\uff1b\u5e76\u53d1\u4f9d\u8d56\u672c\u5730\u6587\u4ef6\u7cfb\u7edf\u7684 SQLite \u9501\u3002"
  ].join("\n"));
  await screen.findByText(/459\.09/);
  const bubble = screen.getByRole("log").querySelector('[data-message-id="delivery-delivered"]')!;
  expect(bubble.textContent).toContain("sundial-1220a");
  expect(bubble.textContent).toContain("python -B sundial.py --help");
  expect(bubble.textContent).toContain("\u5355\u8fdb\u7a0b");
  expect(bubble.textContent).toContain("13 ");
  expect(bubble.textContent).toContain("SQLite");
  expect(bubble.textContent).not.toContain("unittest");
});

it("keeps the storage-only qualifier next to the booking rate in a condensed reply", async () => {
  renderSingleDelivery("sha256:original", [
    "\u5df2\u5728 `calendar` \u4ea4\u4ed8\u79bb\u7ebf\u4f1a\u8bae\u5ba4\u9884\u7ea6\u7a0b\u5e8f\u3001\u4e2d\u6587 README \u548c\u81ea\u52a8\u5316\u6d4b\u8bd5\u3002\u7a0b\u5e8f\u5165\u53e3\u4e3a `main.py`\uff0c\u5177\u4f53\u7528\u6cd5\u89c1 README\u3002",
    "\u5f53\u524d\u5feb\u7167\u7684 13 \u9879 CLI \u529f\u80fd\u6d4b\u8bd5\u6536\u636e\u663e\u793a\u901a\u8fc7\uff0c\u8986\u76d6\u8de8\u5929\u3001\u8fb9\u754c\u76f8\u63a5\u3001\u91cd\u542f\u91cd\u653e\u548c\u7ade\u4e89\u3002",
    "- \u56fa\u5b9a\u79cd\u5b50 `1220`\uff1a10,000 \u7b14\u6210\u529f\u9884\u7ea6\u8017\u65f6 **2.274 \u79d2**\uff0c\u7ea6 **4,397.28 \u7b14/\u79d2**\u3002\u8fd9\u662f WAL/NORMAL \u914d\u7f6e\u4e0b\u7684\u5b58\u50a8\u5c42\u6d4b\u91cf\uff0c\u4e0d\u542b CLI \u542f\u52a8\u5f00\u9500\u3002",
    "- \u5728\u76ee\u5f55\u5185\u8fd0\u884c\u6d4b\u8bd5\uff1a`python -B -m unittest -v test_calendar` \u548c `python -B -m unittest -v test_benchmark`\u3002",
    "- \u5269\u4f59\u9650\u5236\uff1a\u4e0d\u652f\u6301\u65f6\u533a\u8f6c\u6362\u6216\u8de8\u6570\u636e\u5e93\u4e8b\u4ef6\u5bfc\u5165\u3002",
  ].join("\n"));
  await screen.findByText(/4,397\.28/);
  const bubble = screen.getByRole("log").querySelector('[data-message-id="delivery-delivered"]')!;
  expect(bubble.textContent).toMatch(/4,397\.28.*WAL\/NORMAL.*\u4e0d\u542b CLI/u);
});

it("renders Markdown in a standalone HyperAgent instruction without activating links in that source", async () => {
  bridge.request.mockImplementation(async op => ok({ items: op === "listHyperObjectiveInputs" ? [
    { id: "release-input", text: "### Release checklist\n\n- **Review** [changes](https://example.org)" },
  ] : [] }));
  mount(<ConversationMessages objective="release" epoch="db" sent={0} />);
  const log = within(screen.getByRole("log"));
  expect(await log.findByRole("heading", { name: "Release checklist" })).toBeTruthy();
  expect(log.getByText("Review").tagName).toBe("STRONG");
  expect(log.queryByRole("link")).toBeNull();
  expect(log.getByRole("button", { name: "Copy message" })).toBeTruthy();
});

it("formats the decision summary in a blocked HyperAgent reply", async () => {
  bridge.request.mockResolvedValue(ok({ items: [] }));
  const detail = { id: "release", synthesis: { status: "blocked", reason: "workspace_acceptance_incomplete",
    assessment_digest: "sha256:current", summary: "**Pending** tests for `import.mjs`." } };
  mount(<ConversationMessages objective="release" epoch="db" sent={0} detail={detail} />);
  const log = within(screen.getByRole("log"));
  await log.findByText("Delivery did not pass acceptance");
  expect(log.getByText("Pending").tagName).toBe("STRONG");
  expect(log.getByText("import.mjs").tagName).toBe("CODE");
});

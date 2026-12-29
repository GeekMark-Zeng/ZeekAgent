// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { ConversationTurn } from "../../apps/studio/src/features/hyperagent/ConversationTurn";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { execFile } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { promisify } from "node:util";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); vi.resetAllMocks(); });
const ok = (data: unknown) => ({ status: 200, headers: {}, data });

it.each([
  ["model_schema_rejected", "rejected the response format"],
  ["model_request_rejected", "rejected the model request"],
  ["model_failed", "could not complete the request"],
])("explains %s without exposing internal identifiers", (reason, hint) => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ConversationTurn epoch="epoch" row={{ id: "source", conversation_id: "portfolio", status: "failed",
      reason, text: "Check both workspaces." }} />
  </ClientTestContext></PreferencesProvider>);
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toContain(hint);
  expect(alert.textContent).not.toContain(reason);
});

it("explains rejected provider credentials in a failed conversation turn", () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ConversationTurn epoch="epoch" row={{ id: "source", conversation_id: "portfolio", status: "failed",
      reason: "model_authentication_failed", text: "Check both workspaces." }} />
  </ClientTestContext></PreferencesProvider>);
  expect(screen.getByText(/Update authentication in provider settings/)).toBeTruthy();
  expect(screen.queryByText(/model_authentication_failed/)).toBeNull();
});

it("explains how to resend when the original conversation route is no longer permitted", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockRejectedValue(new ServiceError({
    code: "permission_denied", status: 403, retryable: false, message: "Route excluded.",
    details: { reason: "conversation_retry_route_changed" },
  }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ConversationTurn epoch="epoch" row={{ id: "source", conversation_id: "portfolio", status: "failed",
      reason: "model_authentication_failed", text: "Review my project notes." }} />
  </ClientTestContext></PreferencesProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText(/resend the message in a new conversation/i)).toBeTruthy();
  expect(bridge.request).toHaveBeenCalledTimes(1);
});

it("retries the undispatched original work order without sending another chat message", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockResolvedValue(ok({ turn_id: "source", conversation_id: "portfolio" }));
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <ConversationTurn epoch="epoch" row={{ id: "source", conversation_id: "portfolio", status: "reply",
      reason: "undispatched_work_order", text: "Assign both workspaces.", reply: "No deliveries yet." }} />
  </ClientTestContext></PreferencesProvider>);
  expect(screen.getByText("No deliveries yet.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Retry dispatch" }));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("retryHyperConversationTurn",
    expect.objectContaining({ path: { conversation_id: "portfolio", turn_id: "source" },
      body: { database_epoch: "epoch" } })));
  expect(bridge.request.mock.calls.some(([op]) => op === "createHyperObjective")).toBe(false);
});
interface Goal { id: string; conversation_id: string; title: string }

function setup(context: Parameters<typeof clientContext>[0] = {}) {
  const goals: Goal[] = [
    { id: "api", conversation_id: "harbor", title: "Publish the service" },
    { id: "page", conversation_id: "harbor", title: "Verify the page" },
    { id: "pay", conversation_id: "billing", title: "Check invoices" },
  ];
  const chats = [
    { id: "harbor", title: "Harbor ledger", latest_objective_id: "page", objective_count: 2,
      updated_at: "2026-12-04T10:00:00Z" },
    { id: "billing", title: "Billing audit", latest_objective_id: "pay", objective_count: 1,
      updated_at: "2026-12-04T10:01:00Z" },
  ];
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async (op, args) => {
    const goal = goals.find(row => row.id === args.path?.objective_id);
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch", enabled: true });
    if (op === "listHyperConversations") return ok({ items: chats });
    if (op === "getHyperConversation") return ok(chats.find(row => row.id === args.path.conversation_id));
    if (op === "listHyperObjectives") return ok({ items: goals.filter(row =>
      !args.query?.conversation_id || row.conversation_id === args.query.conversation_id).slice().reverse() });
    if (op === "getHyperObjective") return ok({ ...goal, intent: "active", input_revision: 1 });
    if (op === "listHyperConversationInputs") return ok({ items: goals
      .filter(row => row.conversation_id === args.path.conversation_id)
      .map(row => ({ id: row.id + "-source", objective_id: row.id, text: "Original: " + row.title })) });
    if (op === "listHyperObjectiveInputs") return ok({ items: goal ? [
      { id: goal.id + "-source", text: "Original: " + goal.title, input_revision: 1, issuer_kind: "user" }
    ] : [] });
    if (op === "createHyperObjective") {
      const chat = args.query?.conversation_id || "fresh";
      const row = { id: "added-" + goals.length, conversation_id: chat, title: args.body.text };
      goals.push(row);
      return ok({ objective_id: row.id, input_id: row.id + "-source" });
    }
    if (op === "submitHyperObjectiveInput") return ok({ objective_id: goal?.id, input_id: "follow" });
    return ok({ items: [] });
  });
  const show = () => render(<PreferencesProvider><ClientTestContext value={clientContext(context)}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  return { view: show(), show, chats };
}

const composer = () => screen.getByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
const nav = () => screen.getByRole("navigation", { name: "HyperAgent conversations" });
function write(value: string) { fireEvent.change(composer(), { target: { value } }); }
function send() { fireEvent.keyDown(composer(), { key: "Enter" }); }

it("opens the unread objective from its chat row and acknowledges only the displayed reply", async () => {
  let foreground = false;
  const focus = vi.spyOn(document, "hasFocus").mockImplementation(() => foreground);
  const { chats } = setup();
  const original = bridge.request.getMockImplementation()!;
  const marker = { objective_id: "api", message_id: "reply-hturn-service", token: "read-api", revision: 1 };
  let unread = true;
  bridge.request.mockImplementation(async (op, options) => {
    const present = (row: typeof chats[number]) => ({
      ...row, topic: row.id === "harbor" ? "Service handoff" : row.title,
      unread: row.id === "harbor" && unread ? [marker] : [],
    });
    if (op === "listHyperConversations") return ok({ items: chats.map(present) });
    if (op === "getHyperConversation")
      return ok(present(chats.find(chat => chat.id === options.path.conversation_id)!));
    if (op === "listHyperConversationTurns" && options.path.conversation_id === "harbor") return ok({ items: [{
      id: "hturn-service", objective_id: "api", text: "Review the handoff", status: "reply", reply: "Service is ready",
    }] });
    if (op === "markHyperConversationRead") { unread = false; return { status: 204, headers: {}, data: null }; }
    return original(op, options);
  });
  const row = await screen.findByRole("button", { name: "Service handoff" });
  expect(within(row).getByLabelText("Unread messages")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Coordination notifications" })).toBeNull();
  expect(bridge.request.mock.calls.some(([op]) => op === "markHyperConversationRead")).toBe(false);
  fireEvent.click(row);
  await screen.findByText("Service is ready");
  expect(bridge.request.mock.calls.some(([op]) => op === "markHyperConversationRead")).toBe(false);
  foreground = true;
  fireEvent.focus(window);
  await waitFor(() => expect(within(row).queryByLabelText("Unread messages")).toBeNull());
  expect(bridge.request).toHaveBeenCalledWith("markHyperConversationRead", expect.objectContaining({
    path: { conversation_id: "harbor" }, body: { database_epoch: "epoch", objective_id: "api", token: "read-api" },
  }));
  focus.mockRestore();
});

it("acknowledges a visible autonomous completion with the native notification identity", async () => {
  const focus = vi.spyOn(document, "hasFocus").mockReturnValue(true);
  try {
    const { chats } = setup();
    const original = bridge.request.getMockImplementation()!;
    const marker = { objective_id: "api", message_id: "notice_42", token: "read-result", revision: 1 };
    const ref = { task_id: "task", workspace_id: "w", workspace_name: "Inventory", session_id: "source" };
    bridge.request.mockImplementation(async (op, args) => {
      if (op === "getHyperConversation") return ok({ ...chats[0], unread: [marker] });
      if (op === "listHyperNotifications" && args.query.conversation_id === "harbor")
        return ok({ items: [{ id: marker.message_id, objective_id: "api", purpose: "execution_summary",
          state: "recorded", semantic_revision: 1, published_at: "2026-12-27T10:00:00Z",
          execution_summary: [{ ...ref, status: "completed", verification_status: "not_applicable" }],
          stage_previews: [{ ...ref, id: "m", kind: "message", version: 1, label: "Ran seven tests." }],
        }] });
      if (op === "markHyperConversationRead") return { status: 204, headers: {}, data: null };
      return original(op, args);
    });
    fireEvent.click(await screen.findByRole("button", { name: "Harbor ledger" }));
    await screen.findByText("Ran seven tests.");
    await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("markHyperConversationRead",
      expect.objectContaining({ path: { conversation_id: "harbor" },
        body: { database_epoch: "epoch", objective_id: "api", token: "read-result" } })));
  } finally {
    focus.mockRestore();
  }
});

it("acknowledges only the rendered approval revision in a chat with several objectives", async () => {
  const focus = vi.spyOn(document, "hasFocus").mockReturnValue(true);
  const expose = new Map<Element, () => void>();
  vi.stubGlobal("IntersectionObserver", class {
    constructor(private notify: (rows: Partial<IntersectionObserverEntry>[]) => void) {}
    observe(target: Element) {
      this.notify([{ target, isIntersecting: false, intersectionRatio: 0 }]);
      expose.set(target, () => this.notify([{ target, isIntersecting: true, intersectionRatio: 1 }]));
    }
    disconnect() { expose.clear(); }
  });
  try {
    const client = clientContext();
    const { chats } = setup(client);
    const original = bridge.request.getMockImplementation()!;
    const marker = { objective_id: "api", message_id: "notice-review", token: "api-approval", revision: 2 };
    const source = { kind: "approval", label: "Review local export", id: "approval", version: 5,
      session_id: "api-session", workspace_id: "api-workspace", run_id: "api-run", generation: 3 };
    let revision = 1;
    bridge.request.mockImplementation(async (op, options) => {
      if (op === "getHyperConversation") return ok({ ...chats[0], unread: [marker] });
      if (op === "listHyperNotifications" && options.query.conversation_id === "harbor")
        return ok({ items: [{ id: "review", objective_id: "api", purpose: "approval",
          semantic_revision: revision, state: "pending", published_at: "2026-12-10T10:00:00Z",
          source: { ...source, label: revision === 1 ? source.label : "Check the updated export" } }] });
      if (op === "markHyperConversationRead") return { status: 204, headers: {}, data: null };
      return original(op, options);
    });
    fireEvent.click(await screen.findByRole("button", { name: "Harbor ledger" }));
    const log = within(await screen.findByRole("log"));
    await log.findByText("Review local export");
    expect(bridge.request.mock.calls.some(([op]) => op === "markHyperConversationRead")).toBe(false);
    revision = 2;
    act(() => client.api.refresh("listHyperNotifications", { conversation_id: "harbor" }));
    const updated = await log.findByText("Check the updated export");
    expect(bridge.request.mock.calls.some(([op]) => op === "markHyperConversationRead")).toBe(false);
    const bubble = updated.closest(".message")!;
    await waitFor(() => expect(expose.has(bubble)).toBe(true));
    act(() => expose.get(bubble)!());
    await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("markHyperConversationRead",
      expect.objectContaining({ path: { conversation_id: "harbor" },
        body: { database_epoch: "epoch", objective_id: "api", token: "api-approval" } })));
    fireEvent.click(log.getByRole("button", { name: "Review approval" }));
    expect(client.selectSession).toHaveBeenCalledWith("api-session", {
      kind: "approval", id: "approval", version: 5, runId: "api-run", generation: 3,
    });
    expect(bridge.request.mock.calls.some(([op]) => /approve|resolveApproval/i.test(op))).toBe(false);
  } finally {
    vi.unstubAllGlobals();
    focus.mockRestore();
  }
});

it("anchors a legacy plan read to its own request after the current objective changes", async () => {
  const focus = vi.spyOn(document, "hasFocus").mockReturnValue(true);
  try {
    const { chats } = setup();
    const original = bridge.request.getMockImplementation()!;
    const marker = { objective_id: "api", message_id: "reply-service-input", token: "service-plan", revision: 1 };
    bridge.request.mockImplementation(async (op, options) => {
      if (op === "getHyperConversation") return ok({ ...chats[0], unread: [marker] });
      if (op === "listHyperConversationTurns") return ok({ items: [
        { id: "hturn_service", status: "delegated", input_id: "service-input", objective_id: "api",
          text: "Inspect the service", created_at: "2026-12-11T10:00:00Z",
          planning: options.query.include_receipts && { status: "proposed", summary: "I assigned the ledger check." } },
      ] });
      if (op === "listHyperConversationInputs") return ok({ items: [
        { id: "dir", objective_id: "page", text: "Register the docs", created_at: "2026-12-11T10:02:00Z",
          workspace_registrations: options.query.include_receipts && [{
            root_path: "/projects/docs", status: "succeeded", outcome: "registered", workspace_id: "docs",
          }] },
      ] });
      if (op === "markHyperConversationRead") return { status: 204, headers: {}, data: null };
      return original(op, options);
    });
    fireEvent.click(await screen.findByRole("button", { name: "Harbor ledger" }));
    const log = within(await screen.findByRole("log"));
    const request = await log.findByText("Inspect the service");
    expect(request.closest("[data-message-id]")?.getAttribute("data-message-id")).toBe("hturn_service");
    expect(log.queryByText("I assigned the ledger check.")).toBeNull();
    expect(log.getAllByText("Inspect the service")).toHaveLength(1);
    expect(await log.findByText("Workspace registered")).toBeTruthy();
    expect(log.getByText("/projects/docs")).toBeTruthy();
    await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("markHyperConversationRead",
      expect.objectContaining({ body: { database_epoch: "epoch", objective_id: "api", token: "service-plan" } })));
    expect(bridge.request.mock.calls.some(([op]) => op === "listHyperObjectiveInputs")).toBe(false);
  } finally {
    focus.mockRestore();
  }
});

it("confirms a selected conversation and retains it when work blocks deletion", async () => {
  const { chats } = setup();
  const existing = bridge.request.getMockImplementation()!;
  let blocked = true;
  bridge.request.mockImplementation(async (op, args) => {
    if (op !== "deleteHyperConversation") return existing(op, args);
    if (blocked) throw new ServiceError({
      code: "dependency_conflict", status: 409, message: "Busy.", retryable: false,
      details: { reason: "coordination_conversation_busy" },
    });
    chats.splice(0, 1);
    return { status: 204, headers: {}, data: null };
  });
  fireEvent.click(await screen.findByRole("button", { name: "Harbor ledger" }));
  expect(await screen.findByText("Original: Verify the page")).toBeTruthy();
  fireEvent.click(within(nav()).getByRole("button", { name: "Delete conversation · Harbor ledger" }));
  const dialog = screen.getByRole("dialog", { name: "Delete conversation" });
  expect(bridge.request.mock.calls.some(([op]) => op === "deleteHyperConversation")).toBe(false);
  fireEvent.click(within(dialog).getByRole("button", { name: "Delete conversation" }));
  expect((await within(dialog).findByRole("alert")).textContent).toContain("Wait for the work to finish");
  expect(within(nav()).getByRole("button", { name: "Harbor ledger" })).toBeTruthy();
  blocked = false;
  fireEvent.click(within(dialog).getByRole("button", { name: "Delete conversation" }));
  await waitFor(() => expect(within(nav()).queryByRole("button", { name: "Harbor ledger" })).toBeNull());
  expect(screen.queryByText("Original: Verify the page")).toBeNull();
  expect(within(nav()).getByRole("button", { name: "Billing audit" })).toBeTruthy();
  const attempts = bridge.request.mock.calls.filter(([op]) => op === "deleteHyperConversation");
  expect(attempts).toHaveLength(2);
  expect(attempts[0]?.[1]).toMatchObject({
    path: { conversation_id: "harbor" },
    query: { database_epoch: "epoch", updated_at: "2026-12-04T10:00:00Z" },
  });
  expect(attempts[0]?.[1].headers).toEqual(attempts[1]?.[1].headers);
});

it.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")("uses the full width until hover or keyboard focus", async () => {
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Harbor ledger" }));
  await screen.findByText("Original: Verify the page");
  const owner = resolve(".dev/studio-client/tmp/conversation-sidebar");
  await mkdir(owner, { recursive: true });
  const root = await mkdtemp(join(owner, "case-"));
  try {
    const css = ["apps/studio/src/styles.css", "apps/studio/src/features/hyperagent/conversations.css"]
      .map(path => `<link rel="stylesheet" href="${pathToFileURL(resolve(path)).href}">`).join("");
    await writeFile(join(root, "page.html"), `<!doctype html><meta charset=utf-8>${css}
      <section style="width:225px;height:400px">${nav().outerHTML}</section>`);
    const env = { ...process.env };
    delete env.ELECTRON_RUN_AS_NODE;
    const electron = (await import("electron")).default as unknown as string;
    await promisify(execFile)(electron, [resolve("tests/client/helpers/measure-conversation-row.cjs"), root],
      { env, windowsHide: true, timeout: 18000 });
    const { idle, hovered, left, focused } = JSON.parse(await readFile(join(root, "layout.json"), "utf8"));
    expect([idle.visible, hovered.visible, left.visible, focused.visible]).toEqual([false, true, false, true]);
    expect(idle.width - hovered.width).toBeGreaterThan(20);
    expect(left.width).toBe(idle.width);
  } finally {
    await rm(root, { recursive: true, force: true, maxRetries: 3, retryDelay: 100 });
  }
}, 25000);

it("submits a greeting as conversation and shows the answer without selecting an objective", async () => {
  setup();
  const existing = bridge.request.getMockImplementation()!;
  let accept!: (value: ReturnType<typeof ok>) => void;
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "createHyperObjective") {
      expect(options.body.interpretation).toBe("conversation");
      return new Promise((resolve) => { accept = resolve; });
    }
    if (op === "listHyperConversationTurns") return ok({ items: [{
      id: "greeting", conversation_id: "greeting-chat", text: "hi", status: "reply", reply: "Hello from HyperAgent.",
      created_at: "2026-11-27T10:00:00Z", responded_at: "2026-11-27T10:00:01Z",
    }] });
    return existing(op, options);
  });
  await screen.findByRole("textbox", { name: "Message HyperAgent" });
  write("hi"); send();
  expect(within(screen.getByRole("log")).getByText("hi").closest(".message.user")).toBeTruthy();
  expect(composer().value).toBe("");
  await act(async () => accept(ok({ conversation_id: "greeting-chat", turn_id: "greeting" })));
  expect(await screen.findByText("Hello from HyperAgent.")).toBeTruthy();
  expect(screen.queryByText("Which workspace should handle this?")).toBeNull();
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperTargetResolutions")).toBe(false);
});

it("keeps keyboard focus on the transcript while a restored objective resolves its conversation", async () => {
  const scope = "http://127.0.0.1:8765";
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", scope, "epoch"]), "api");
  setup();
  const original = bridge.request.getMockImplementation()!;
  let release!: () => void;
  const detail = new Promise<void>(resolve => { release = resolve; });
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation === "getHyperObjective") await detail;
    return original(operation, options);
  });
  await screen.findByText("Original: Publish the service");
  screen.getByRole("log").focus();
  expect(document.activeElement).toBe(screen.getByRole("log"));
  await act(async () => { release(); });
  await screen.findByText("Original: Verify the page");
  expect(document.activeElement).toBe(screen.getByRole("log"));
});

it("keeps new goals, follow-ups and independent chats on their intended destinations", async () => {
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Harbor ledger" }));
  expect(await screen.findByText("Original: Verify the page")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "New objective" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Objective history" }));
  fireEvent.click(await screen.findByRole("button", { name: "Publish the service" }));
  expect(await screen.findByText("Original: Publish the service")).toBeTruthy();
  write("Check the status"); send();
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("submitHyperObjectiveInput",
    expect.objectContaining({ path: { objective_id: "api" } })));
  fireEvent.click(within(nav()).getByRole("button", { name: "New conversation" }));
  expect(screen.queryByText("Original: Publish the service")).toBeNull();
  write("Start a separate audit"); send();
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("createHyperObjective",
    expect.objectContaining({ query: { new_conversation: true } })));
});

it("leaves execution mode to the workspace and preserves slash text in HyperAgent", async () => {
  setup();
  fireEvent.click(await screen.findByRole("button", { name: "Harbor ledger" }));
  await screen.findByText("Original: Verify the page");
  fireEvent.click(screen.getByRole("button", { name: "Task settings" }));
  const goal = await screen.findByRole("switch", { name: "Goal mode" });
  expect(screen.queryByRole("group", { name: "Workspace task mode" })).toBeNull();
  fireEvent.keyDown(goal, { key: "Escape" });
  write("/standard is a directory."); send();
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("submitHyperObjectiveInput",
    expect.objectContaining({ body: expect.objectContaining({
      text: "/standard is a directory.", new_task_settings: { permission_level: "workspace_full" },
    }) })));
});

it.each(["", "previous-request"])("retains legacy mode only for the unresolved submission %s", async key => {
  const slot = JSON.stringify(["zeek-hyper-draft", "http://127.0.0.1:8765", "epoch", ""]);
  const message = "Review both workspaces";
  localStorage.setItem(slot, JSON.stringify({ key, text: message, harness: "sim", permission: "workspace_readonly" }));
  setup();
  await screen.findByDisplayValue(message);
  send();
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("createHyperObjective", expect.objectContaining({
    body: expect.objectContaining({
      text: message, execution_settings: { permission_level: "workspace_readonly", ...(key && { harness_mode: "sim" }) },
    }),
  })));
});

it("uses the composer settings after clarifying a separate task from an existing goal", async () => {
  setup();
  const text = "Start a separate task to check the docs.";
  const question = "Should this be added to the current task or be a separate task?";
  const turns: object[] = [];
  const request = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (op, args) => {
    if (op === "submitHyperObjectiveInput") {
      const newTask = args.body.text === text;
      const id = newTask ? "new-task" : "clarified";
      turns.unshift(newTask ? { id, status: "delegated", objective_id: "docs", input_id: "docs-source", text }
        : { id, status: "clarify", objective_id: "page", text: args.body.text, reply: question });
      return ok({ turn_id: id, conversation_id: "harbor" });
    }
    if (op === "listHyperConversationTurns") return ok({ items: turns });
    if (op === "getHyperObjective" && args.path.objective_id === "docs")
      return ok({ id: "docs", intent: "active", title: "Check docs", conversation_id: "harbor", input_revision: 1 });
    if (op === "listHyperObjectiveInputs" && args.path.objective_id === "docs")
      return ok({ items: [{ id: "docs-source", text, issuer_kind: "user", input_revision: 1 }] });
    return request(op, args);
  });
  fireEvent.click(await screen.findByRole("button", { name: "Harbor ledger" }));
  await screen.findByText("Original: Verify the page");
  const settings = screen.getByRole("button", { name: "Task settings" });
  fireEvent.click(settings);
  fireEvent.click(await screen.findByRole("option", { name: "Workspace access" }));
  const goalMode = screen.getByRole("switch", { name: "Goal mode" });
  fireEvent.click(goalMode);
  fireEvent.keyDown(goalMode, { key: "Escape" });
  expect(settings.getAttribute("aria-expanded")).toBe("false");
  write("Add a docs check."); send();
  expect(await screen.findByText(question)).toBeTruthy();
  write(text); send();
  expect(await within(screen.getByRole("log")).findByText(text)).toBeTruthy();
  expect(await within(screen.getByRole("log")).findByText("Original: Verify the page")).toBeTruthy();
  expect(bridge.request).toHaveBeenCalledWith("submitHyperObjectiveInput", expect.objectContaining({
    path: { objective_id: "page" },
    body: { database_epoch: "epoch", interpretation: "conversation", text,
      new_task_settings: { permission_level: "workspace_full", verification_strategy: "goal" } },
  }));
  expect(within(nav()).getByRole("button", { name: "Harbor ledger" }).getAttribute("aria-current")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "Task settings" }));
  expect((await screen.findByRole("option", { name: "Workspace access" }))
    .getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("switch", { name: "Goal mode" }).getAttribute("aria-checked")).toBe("false");
});

it("restores each chat's selected goal and unfinished task draft after reopening the page", async () => {
  const { view, show } = setup();
  fireEvent.click(await screen.findByRole("button", { name: "Harbor ledger" }));
  await screen.findByText("Original: Verify the page");
  write("Draft for Harbor");
  fireEvent.click(within(nav()).getByRole("button", { name: "Billing audit" }));
  await screen.findByText("Original: Check invoices");
  expect(composer().value).toBe("");
  write("Draft for billing");
  fireEvent.click(within(nav()).getByRole("button", { name: "Harbor ledger" }));
  expect(composer().value).toBe("Draft for Harbor");
  view.unmount(); show();
  await screen.findByRole("button", { name: "Harbor ledger" });
  expect(composer().value).toBe("Draft for Harbor");
  fireEvent.click(within(nav()).getByRole("button", { name: "Billing audit" }));
  expect(composer().value).toBe("Draft for billing");
});

it("retains per-task grants across a chat-only first turn before the first delegation", async () => {
  setup();
  const request = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "createHyperObjective") return ok({ conversation_id: "new-chat", turn_id: "greeting" });
    if (op === "getHyperConversation" && options.path.conversation_id === "new-chat")
      return ok({ id: "new-chat", title: "Greeting", objective_count: 0 });
    if (op === "listHyperConversationTurns" && options.path.conversation_id === "new-chat")
      return ok({ items: [{ id: "greeting", status: "reply", text: "Hello", reply: "Welcome back." }] });
    return request(op, options);
  });
  fireEvent.click(await screen.findByRole("button", { name: "Task settings" }));
  fireEvent.click(await screen.findByRole("option", { name: "Use per-task grants" }));
  write("Hello"); send();
  await screen.findByText("Welcome back.");
  fireEvent.click(screen.getByRole("button", { name: "Task settings" }));
  expect((await screen.findByRole("option", { name: "Use per-task grants" }))
    .getAttribute("aria-selected")).toBe("true");
  expect(bridge.request).toHaveBeenCalledWith("createHyperObjective", expect.objectContaining({
    body: { database_epoch: "epoch", text: "Hello", interpretation: "conversation" },
  }));
});

it("replays an unresolved first message from before conversations with its original request scope", async () => {
  const slot = JSON.stringify(["zeek-hyper-draft", "http://127.0.0.1:8765", "epoch", ""]);
  localStorage.setItem(slot, JSON.stringify({ key: "previous-request", text: "Recover this draft" }));
  setup();
  await screen.findByDisplayValue("Recover this draft");
  send();
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("createHyperObjective", {
    headers: { "Idempotency-Key": "previous-request" },
    body: { database_epoch: "epoch", text: "Recover this draft" },
  }));
});

it("opens the original goal and its conversation from a workspace while another chat was last selected", async () => {
  const scope = "http://127.0.0.1:8765";
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", scope, "epoch"]), "pay");
  localStorage.setItem(JSON.stringify(["zeek-hyper-conversations", scope, "epoch", null]), "billing");
  setup({ objectiveSource: { databaseEpoch: "epoch", objectiveId: "api", inputId: "api-source", revision: 1 } });
  expect(await screen.findByText("Original: Publish the service")).toBeTruthy();
  await waitFor(() => expect(within(nav()).getByRole("button", { name: "Harbor ledger" })
    .getAttribute("aria-current")).toBe("true"));
  const original = within(screen.getByRole("log")).getByText("Original: Publish the service");
  await waitFor(() => expect(document.activeElement).toBe(original.closest(".message.user")));
  expect(screen.queryByText("Original: Check invoices")).toBeNull();
});

it("keeps a Markdown heading readable in the conversation list and header without trimming the message", async () => {
  const source = "## **Release checks**\n\n| Team | Review |\n|---|---|\n| **API** | retries |";
  const row = { id: "check", title: source.replace(/\s+/g, " "), objective_count: 0 };
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async op => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch", enabled: true });
    if (op === "listHyperConversations") return ok({ items: [row, { id: "issue", title: "#123 C# | API" }] });
    if (op === "getHyperConversation") return ok(row);
    if (op === "listHyperConversationTurns") return ok({ items: [
      { id: "source", conversation_id: "check", text: source, status: "reply", reply: "Received." },
    ] });
    return ok({ items: [] });
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  const title = await screen.findByRole("button", { name: "Release checks" });
  expect(title.textContent).not.toContain("|");
  expect(within(nav()).getByRole("button", { name: "#123 C# | API" })).toBeTruthy();
  fireEvent.click(title);
  const log = within(await screen.findByRole("log"));
  expect(await log.findByRole("table")).toBeTruthy();
  expect(document.querySelector(".hyper-chat-heading")?.textContent).toBe("Release checks");
});

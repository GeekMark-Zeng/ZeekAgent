// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../src/features/hyperagent/HyperAgentPage";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup(language = "en") {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language }));
  const context = clientContext();
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <HyperAgentPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}
const ok = (data: unknown) => ({ status: 200, headers: {}, data });

it("adds substantiated stage results, blockers, and delivery replies to the conversation in time order", async () => {
  localStorage.setItem(JSON.stringify(["zeek-hyper-selection", "http://127.0.0.1:8765", "epoch"]), "goal");
  const notice = entry("live");
  const source = { ...notice.source, id: "reply", kind: "message", label: "Ledger balanced." };
  const stage = { ...entry("batch"), purpose: "stage", source_count: 1, source: null, state: "recorded",
    published_at: "2026-11-21T02:00:00Z", stage_previews: [source] };
  const early = { ...stage, id: "early", purpose: "workspace_report", stage_previews: [],
    published_at: "2026-11-21T01:00:00Z", source: { ...source, id: "live-result", kind: "workspace_report",
      report_kind: "result", label: "The checked opening balance is 20." } };
  const final = { ...entry("delivery"), purpose: "final", state: "recorded", source: null };
  const completion = { id: final.id, outcome_count: 1, published_at: "2026-11-21T05:00:00Z",
    synthesis: { status: "verified", summary: "Both ledgers reconcile." } };
  const incoming = { ...entry("other"), objective_id: "another" };
  let published = false;
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch" });
    if (op === "getHyperObjective") return ok({ id: "goal", title: "Check both ledgers", completion });
    if (op === "listHyperObjectiveInputs") return ok({ items: [
      { id: "followup", input_revision: 2, text: "Check the West ledger too.", created_at: "2026-11-21T03:00:00Z" },
      { id: "first", input_revision: 1, text: "Reconcile the ledgers.", created_at: "2026-11-21T00:00:00Z",
        completions: [completion] },
    ] });
    if (op === "listHyperNotifications") return ok({ unread_count: 1, items:
      options.query.limit === 0 || !published ? [] : [final, notice, stage, incoming, early],
    });
    if (op === "listHyperNotificationSources") return ok({ items: [{ source }] });
    return ok({ items: [] });
  });
  const { api } = setup();
  const log = await screen.findByRole("log");
  await within(log).findByText("Reconcile the ledgers.");
  published = true;
  api.refresh("listHyperNotifications", { objective_id: "goal" });
  const stageReply = (await within(log).findByText("Ledger balanced.")).closest(".message.assistant");
  const earlyReply = (await within(log).findByText(early.source.label)).closest(".message.assistant")!;
  expect(within(earlyReply as HTMLElement).getByText("Awaiting acceptance")).toBeTruthy();
  expect(within(earlyReply as HTMLElement).queryByText("Decision requested")).toBeNull();
  const blockerReply = within(log).getByText("Review live").closest(".message.assistant");
  expect(stageReply?.querySelector("footer")?.textContent).toContain("HyperAgent");
  expect(blockerReply?.querySelector("time")?.getAttribute("datetime")).toBe(notice.published_at);
  expect(within(log).queryByText("Review other")).toBeNull();
  expect(within(log).getByRole("button", { name: "Review approval" })).toBeTruthy();
  const conversation = log.textContent!;
  expect(conversation).toMatch(/Reconcile the ledgers\..*opening balance is 20\..*Ledger balanced\..*Check the West ledger too\..*Review live.*Both ledgers reconcile\./s);
  expect(within(log).getAllByText("Objective delivered")).toHaveLength(1);
  expect(screen.queryByRole("region", { name: "HyperAgent updates" })).toBeNull();
  expect(bridge.request.mock.calls.some(([op]) => op === "markHyperNotificationRead")).toBe(false);
  expect(bridge.request.mock.calls.some(([op]) => op === "listHyperNotificationSources")).toBe(false);

  fireEvent.click(screen.getByRole("button", { name: "Coordination notifications" }));
  expect(await screen.findByRole("region", { name: "Coordination notifications" })).toBeTruthy();
  expect(screen.getByRole("textbox", { name: "Message HyperAgent" })).toBeTruthy();
});

it("keeps a read but unanswered approval in the pending view and leaves resolved notifications in history", async () => {
  const pending = { ...entry("waiting"), read_revision: 3 };
  const resolved = { ...entry("settled"), state: "resolved", source: null };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch" });
    if (op === "listHyperNotifications") return ok({
      items: options.query.limit === 0 ? [] : options.query.pending_only ? [pending] : [resolved, pending],
      unread_count: 0,
    });
    return ok({ items: [] });
  });
  setup();
  fireEvent.click(await screen.findByRole("button", { name: /Coordination notifications/ }));
  expect(await screen.findByText("Resolved")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Awaiting action" }));
  await waitFor(() => expect(screen.queryByText("Resolved")).toBeNull());
  const row = (await screen.findByText("Review waiting")).closest("li")!;
  expect(row.getAttribute("data-unread")).toBe("false");
  expect(within(row).getByRole("button", { name: "Review approval" })).toBeTruthy();
  expect(bridge.request.mock.calls).toContainEqual([
    "listHyperNotifications", expect.objectContaining({ query: { limit: 50, pending_only: true } }),
  ]);
});

it("identifies the requesting workspace when a decision notification opens its original report", async () => {
  const source = {kind:"workspace_report",id:"report",version:1,task_id:"work",workspace_id:"west",
    workspace_name:"West ledger",session_id:"chat",run_id:"run",generation:2,digest:"digest"};
  const notice = {...entry("decision"),purpose:"workspace_report",state:"recorded",source};
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return ok({database_epoch:"local"});
    if (op === "listHyperNotifications") return ok({items:[notice],unread_count:1});
    if (op === "markHyperNotificationRead") return ok({notification_id:"decision",read_revision:3});
    if (op === "listHyperTaskReports") return ok({items:[{...source,summary:"Confirm the export version."}]});
    return ok({items:[]});
  });
  setup();
  fireEvent.click(await screen.findByRole("button",{name:"Coordination notifications"}));
  fireEvent.click(await screen.findByRole("button",{name:"Open workspace report"}));
  expect(await screen.findByText("Confirm the export version.")).toBeTruthy();
  expect(screen.getByRole("heading",{name:"West ledger"})).toBeTruthy();
  expect(screen.getByText("Check both ledgers")).toBeTruthy();
});
const entry = (id: string) => ({
  id,
  objective_id: "goal",
  objective_title: "Check both ledgers",
  purpose: "approval",
  state: "pending",
  semantic_revision: 3,
  read_revision: 0,
  published_at: "2026-11-21T04:00:00Z",
  source: {
    kind: "approval",
    id: "approval-" + id,
    version: 5,
    run_id: "run",
    generation: 2,
    workspace_id: "west",
    workspace_name: "West ledger",
    session_id: "session",
    label: "Review " + id,
  },
});

it("uses the selected interface language for notification timestamps", async () => {
  const notice = entry("localized");
  bridge.request.mockImplementation(async (op) =>
    op === "getHyperAgent"
      ? ok({ database_epoch: "local" })
      : ok({ items: [notice], unread_count: 1 }),
  );
  setup("zh-CN");
  fireEvent.click(
    await screen.findByRole("button", { name: "\u534f\u8c03\u901a\u77e5" }),
  );
  const row = (await screen.findByText("Review localized")).closest("li")!;
  const localized = new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium",
    timeStyle: "medium",
    hourCycle: "h23",
  });
  expect(row.querySelector("time")?.textContent).toBe(
    localized.format(new Date(notice.published_at)),
  );
});

it("opens exactly the selected native approval and acknowledges only its displayed revision", async () => {
  const notices = [entry("first"), entry("second")];
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch" });
    if (op === "listHyperNotifications")
      return ok({
        items: notices.slice(0, options.query.limit),
        unread_count: notices.filter((n) => !n.read_revision).length,
      });
    if (op === "markHyperNotificationRead") {
      const match = notices.find((n) => n.id === options.path.notification_id)!;
      match.read_revision = options.body.semantic_revision;
      return ok({
        notification_id: match.id,
        read_revision: match.read_revision,
      });
    }
    return ok({ items: [] });
  });
  const context = setup();
  fireEvent.click(
    await screen.findByRole("button", { name: /Coordination notifications/ }),
  );
  const first = (await screen.findByText("Review first")).closest("li")!;
  expect(
    bridge.request.mock.calls.filter(
      ([op]) => op === "markHyperNotificationRead",
    ),
  ).toHaveLength(0);
  fireEvent.click(
    within(first).getByRole("button", { name: "Review approval" }),
  );
  await waitFor(() =>
    expect(context.selectSession).toHaveBeenCalledWith("session", {
      kind: "approval",
      id: "approval-first",
      version: 5,
      runId: "run",
      generation: 2,
    }),
  );
  expect(context.selectWorkspace).toHaveBeenCalledWith("west");
  expect(
    bridge.request.mock.calls.filter(
      ([op]) => op === "markHyperNotificationRead",
    ),
  ).toEqual([
    [
      "markHyperNotificationRead",
      expect.objectContaining({
        path: { notification_id: "first" },
        body: { database_epoch: "epoch", semantic_revision: 3 },
        headers: { "Idempotency-Key": expect.any(String) },
      }),
    ],
  ]);
  expect(notices[1].read_revision).toBe(0);
});

it("loads stage sources on demand and opens the recorded version of a workspace reply", async () => {
  const stage = {
    ...entry("stage"),
    purpose: "stage",
    state: "recorded",
    source: null,
    source_count: 2,
  };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "epoch" });
    if (op === "listHyperNotifications")
      return ok({ items: [stage], unread_count: 1 });
    if (op === "markHyperNotificationRead")
      return ok({ notification_id: "stage", read_revision: 3 });
    if (op === "listHyperNotificationSources") {
      const next = options.query.cursor === "next";
      return ok({
        next_cursor: next ? null : "next",
        items: [
          {
            id: next ? "b" : "a",
            state: "recorded",
            source: {
              kind: "message",
              id: next ? "message-b" : "message-a",
              workspace_id: "ws",
              workspace_name: next ? "East" : "West",
              session_id: "source-session",
              run_id: "local-run",
              generation: 4,
              version: 6,
              digest: "sha256:original",
            },
          },
        ],
      });
    }
    return ok({ items: [] });
  });
  const context = setup();
  fireEvent.click(
    await screen.findByRole("button", { name: /Coordination notifications/ }),
  );
  const toggle = await screen.findByRole("button", {
    name: /Workspace results/,
  });
  expect(
    bridge.request.mock.calls.some(
      ([op]) => op === "listHyperNotificationSources",
    ),
  ).toBe(false);
  fireEvent.click(toggle);
  fireEvent.click(await screen.findByRole("button", { name: "Next page" }));
  fireEvent.click(await screen.findByRole("button", { name: /East/ }));
  expect(context.selectSession).toHaveBeenCalledWith("source-session", {
    kind: "message",
    id: "message-b",
    version: 6,
    digest: "sha256:original",
    runId: "local-run",
    generation: 4,
  });
});

it("opens a historical delivery at the original input revision after the goal has changed", async () => {
  const final = {
    ...entry("old-report"),
    purpose: "final",
    state: "recorded",
    source: null,
    source_count: 0,
  };
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getHyperAgent") return ok({ database_epoch: "archive" });
    if (op === "listHyperNotifications")
      return ok({ items: [final], unread_count: 1 });
    if (op === "markHyperNotificationRead")
      return ok({
        notification_id: final.id,
        objective_id: "goal",
        read_revision: 3,
      });
    if (op === "getHyperObjective")
      return ok({ id: "goal", input_revision: 100, intent: "active" });
    if (op === "listHyperObjectiveInputs" && options.query.input_revision === 3)
      return ok({
        items: [
          {
            id: "first",
            text: "Original delivery request",
            input_revision: 3,
            completions: [
              {
                id: final.id,
                outcome_count: 2,
                published_at: final.published_at,
              },
            ],
          },
        ],
      });
    return ok({ items: [] });
  });
  setup();
  fireEvent.click(
    await screen.findByRole("button", { name: /Coordination notifications/ }),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Open delivery receipt" }),
  );
  expect(await screen.findByText("Original delivery request")).toBeTruthy();
  expect(screen.getByText("Previously delivered")).toBeTruthy();
  expect(screen.queryByText("Objective delivered")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "Show full conversation" }),
  );
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.some(
        ([op, opt]) =>
          op === "listHyperObjectiveInputs" && !opt.query.input_revision,
      ),
    ).toBe(true),
  );
});
